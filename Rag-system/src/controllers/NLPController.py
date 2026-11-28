from helpers.config import get_settings
import time 
from .BaseController import BaseController
from models.db_schemes import Project, DataChunk
from stores.llm.LLMEnums import DocumentTypeEnum,OpenAIEnums, CoHereEnums
from typing import List
import json
from models.ChunkModel import ChunkModel
from .ProcessController import ProcessController
import os
import base64
from fastapi.concurrency import run_in_threadpool
from models.db_schemes import RetrievedDocument


class NLPController(BaseController):

    def __init__(self, vectordb_client, generation_client, 
                 embedding_client,reranker_client ,template_parser):
        super().__init__()
        self.vectordb_client = vectordb_client
        self.generation_client = generation_client
        self.embedding_client = embedding_client
        self.reranker_client = reranker_client
        self.template_parser = template_parser
        self.process_controller = None
        self.vlm_client = None

    def query_requires_visual_analysis(self, query: str) -> bool:
        visual_keywords = [
            "أين",
            "مكان",
            "يظهر",
            "شكل",
            "صورة",
            "الصورة",
            "جدول",
            "مخطط",
            "رسم",
            "لون",
            "ختم",
            "توقيع",
            "شعار",
            "أعلى",
            "أسفل",
            "يمين",
            "يسار",
            "where",
            "location",
            "appears",
            "image",
            "picture",
            "table",
            "chart",
            "diagram",
            "color",
            "signature",
            "logo",
            "top",
            "bottom",
            "left",
            "right",
        ]

        query_lower = query.lower()

        return any(
            keyword.lower() in query_lower
            for keyword in visual_keywords
        )

    def create_collection_name(self, project_id: str):
        return f"collection_{self.vectordb_client.default_vector_size}_{project_id}".strip()
    
    async def reset_vector_db_collection(self, project: Project):
        collection_name = self.create_collection_name(project_id=project.project_id)
        return await self.vectordb_client.delete_collection(collection_name=collection_name)
    
    async def get_vector_db_collection_info(self, project: Project):
        collection_name = self.create_collection_name(project_id=project.project_id)
        collection_info = await self.vectordb_client.get_collection_info(collection_name=collection_name)

        return json.loads(
            json.dumps(collection_info, default=lambda x: x.__dict__)
        )
    
    async def index_into_vector_db(self, project: Project, chunks: List[DataChunk],
                                   chunks_ids: List[int], 
                                   do_reset: bool = False):
        
        # step1: get collection name
        collection_name = self.create_collection_name(project_id=project.project_id)

        # step2: manage items
        texts = [ c.chunk_text for c in chunks ]
        metadata = [ c.chunk_metadata for c in  chunks]
        # ===================== DEBUG =====================

        print("\n========== INDEX DEBUG ==========")
        print("chunks:", len(chunks))
        print("chunk_ids:", chunks_ids)
        print("texts type:", type(texts))
        print("texts count:", len(texts))

        for i, text in enumerate(texts[:3]):
            print(f"text[{i}] type:", type(text))
            print(f"text[{i}] value:", repr(text[:200] if text else text))

        print("=================================\n")

        vectors = self.embedding_client.embed_text(text=texts, 
                        document_type=DocumentTypeEnum.DOCUMENT.value)

        print("\n========== VIDEO/DOCUMENT EMBEDDING DEBUG ==========")
        print("texts type:", type(texts))
        print("texts len:", len(texts) if texts is not None else None)
        print("first text:", texts[0][:300] if texts else None)
        print("vectors type:", type(vectors))
        print("vectors len:", len(vectors) if vectors is not None else None)
        print("====================================================\n")

        # step3: create collection if not exists
        _ = await self.vectordb_client.create_collection(
            collection_name=collection_name,
            embedding_size=self.embedding_client.embedding_size,
            do_reset=do_reset,
        )

        # step4: insert into vector db
        _ = await self.vectordb_client.insert_many(
            collection_name=collection_name,
            texts=texts,
            metadata=metadata,
            vectors=vectors,
            record_ids=chunks_ids,
        )

        return True

    async def search_vector_db_collection(
    self,
    project: Project,
    text: str,
    limit: int = 10,
    file_id: str = None,
    db_client = None,
    ):
        # 1. البحث الدلالي (Semantic Search)
        query_vector = (await run_in_threadpool(
            self.embedding_client.embed_text,
            text=text,
            document_type=DocumentTypeEnum.QUERY.value,
        ))[0]
        collection_name = self.create_collection_name(project_id=project.project_id)
        
        semantic_results = await self.vectordb_client.search_by_vector(
            collection_name=collection_name,
            vector=query_vector,
            limit=limit,
            file_id=file_id
        )

        # 2. البحث بالكلمات المفتاحية (BM25 via Postgres)
        keyword_results = []
        if db_client:
            chunk_model = await ChunkModel.create_instance(db_client=db_client)
            keyword_results = await chunk_model.search_full_text(
                project_id=project.project_id,
                query=text,
                limit=limit
            )

        # 3. دمج النتائج (Reciprocal Rank Fusion - RRF)
        # بنعطي كل نتيجة نقاط بناءً على ترتيبها في القايمتين
        fused_results = {}
        
        # وزن البحث الدلالي
        for rank, doc in enumerate(semantic_results):
            score = 1.0 / (60 + rank) 
            fused_results[doc.chunk_id] = {"doc": doc, "score": score}

        # وزن البحث بالكلمات المفتاحية
        for rank, chunk in enumerate(keyword_results):
            score = 1.0 / (60 + rank)
            if chunk.chunk_id in fused_results:
                # لو موجود في الاتنين، بنجمع النقاط
                fused_results[chunk.chunk_id]["score"] += score
            else:
                doc = RetrievedDocument(
                    text=chunk.chunk_text,
                    chunk_id=chunk.chunk_id,
                    metadata=chunk.chunk_metadata,
                    score=0.0
                )
                fused_results[chunk.chunk_id] = {"doc": doc, "score": score}

        # ترتيب النتائج النهائية
        sorted_results = sorted(fused_results.values(), key=lambda x: x["score"], reverse=True)
        final_docs = [item["doc"] for item in sorted_results[:limit]]

        # 4. تطبيق الريرنك (Reranker) على النتائج المدمجة
        settings = get_settings()
        if settings.RERANK_ENABLED:
            rerank_candidates = final_docs[:10]   # بدل 20
            reranked = await run_in_threadpool(
                self.reranker_client.rerank,
                query=text,
                documents=rerank_candidates,
                top_k=settings.FINAL_CONTEXTS,
            )
            return reranked
            
        return final_docs[:settings.FINAL_CONTEXTS]
        
    async def expand_neighbors(self, retrieved_documents, db_client):
        settings = get_settings()
        window = getattr(settings, "NEIGHBOR_WINDOW", 1)
        min_rerank = getattr(settings, "NEIGHBOR_MIN_RERANK", 0.5)

        if window <= 0 or db_client is None:
            return retrieved_documents

        chunk_model = await ChunkModel.create_instance(db_client=db_client)

        expanded, seen = [], set()

        def add(doc):
            if doc.chunk_id not in seen:
                expanded.append(doc)
                seen.add(doc.chunk_id)

        for rank, doc in enumerate(retrieved_documents):
            add(doc)

            # بنوسع دايماً لو كانت أعلى نتيجة، أو لو الـ rerank_score بتاعها عالي
            is_top = rank == 0
            weak = doc.rerank_score is not None and doc.rerank_score < min_rerank
            
            # لو النتيجة ضعيفة ومش أعلى نتيجة، متوسعهاش
            if weak and not is_top:
                continue

            anchor = await chunk_model.get_chunk(chunk_id=doc.chunk_id)
            if not anchor:
                continue

            neighbors = []
            for cid in range(doc.chunk_id - window, doc.chunk_id + window + 1):
                if cid == doc.chunk_id or cid in seen:
                    continue

                chunk = await chunk_model.get_chunk(chunk_id=cid)

                # لازم يكون من نفس الملف
                if not chunk or chunk.chunk_asset_id != anchor.chunk_asset_id:
                    continue
                if not chunk.chunk_text:
                    continue

                neighbors.append(
                    doc.model_copy(update={
                        "chunk_id": chunk.chunk_id,
                        "text": chunk.chunk_text,
                        "metadata": chunk.chunk_metadata or {},
                        "score": 0.0,
                        "rerank_score": None,
                    })
                )

            for n in sorted(neighbors, key=lambda d: d.chunk_id):
                add(n)

        return expanded    
        
    def merge_consecutive_chunks(self, docs):
        by_id = {d.chunk_id: d for d in docs}
        pos = {d.chunk_id: i for i, d in enumerate(docs)}

        groups, cur = [], []
        for cid in sorted(by_id):
            if cur and cid == cur[-1] + 1:
                cur.append(cid)
            else:
                if cur:
                    groups.append(cur)
                cur = [cid]
        if cur:
            groups.append(cur)

        groups.sort(key=lambda g: min(pos[c] for c in g))
        return [" ".join(by_id[c].text.strip() for c in g) for g in groups]

    async def enrich_retrieved_documents(self,retrieved_documents,db_client):
        chunk_model = await ChunkModel.create_instance(
            db_client=db_client
        )

        enriched_documents = []

        for document in retrieved_documents:

            if document.chunk_id is None:
                continue

            chunk = await chunk_model.get_chunk(
                chunk_id=document.chunk_id
            )

            if not chunk:
                continue

            asset = chunk.asset

            page = None

            if chunk.chunk_metadata:
                page = chunk.chunk_metadata.get("page")

            enriched_documents.append({
                "text": document.text,
                "score": document.score,
                "chunk_id": document.chunk_id,
                "metadata": document.metadata,
                "asset_id": chunk.chunk_asset_id,
                "file_id": asset.asset_name if asset else None,
                "page": page
            })

        return enriched_documents

    async def prepare_multimodal_documents(self,project: Project,query: str,limit: int,db_client):
        retrieved_documents = await self.search_vector_db_collection(
            project=project,
            text=query,
            limit=limit,
        )
       
        enriched_documents = await self.enrich_retrieved_documents(
            retrieved_documents=retrieved_documents,
            db_client=db_client
        )
        print("========== MULTIMODAL DEBUG ==========")
        print("retrieved_documents:", retrieved_documents)
        print("enriched_documents:", enriched_documents)
        print("======================================")

        if self.process_controller is None:
            self.process_controller = ProcessController(
                project_id=project.project_id
            )

        if self.vlm_client is None:
            self.vlm_client = self.process_controller.vlm_client

        for document in enriched_documents:

            file_id = document.get("file_id")
            page = document.get("page")

            if not file_id:
                document["image"] = None
                continue

            file_ext = os.path.splitext(file_id)[-1].lower()

            # ==========================================
            # PDF
            # ==========================================

            if file_ext == ".pdf":

                if not page:
                    document["image"] = None
                    continue

                image_base64 = (
                    self.process_controller
                    .get_pdf_page_image_base64(
                        file_id=file_id,
                        page_number=page
                    )
                )

                document["image"] = image_base64

            # ==========================================
            # Image
            # ==========================================

            elif file_ext in (
                ".jpg",
                ".jpeg",
                ".png",
                ".webp"
            ):

                image_path = os.path.join(
                    self.process_controller.project_path,
                    file_id
                )

                try:

                    with open(image_path, "rb") as image_file:

                        image_bytes = image_file.read()

                    processed_bytes, image_type = (
                        self.process_controller.preprocess_image(
                            image_bytes=image_bytes
                        )
                    )

                    document["image"] = base64.b64encode(
                        processed_bytes
                    ).decode("utf-8")

                except Exception as e:

                    print(
                        f"Error loading image {file_id}: {e}"
                    )

                    document["image"] = None

            else:

                document["image"] = None

        print("========== AFTER IMAGE PREPARATION ==========")

        for i, document in enumerate(enriched_documents):
            print(
                f"Document {i} | "
                f"file_id={document.get('file_id')} | "
                f"image_exists={bool(document.get('image'))}"
            )

        print("==============================================")

        return enriched_documents
    

   
    async def analyze_multimodal_documents(
    self,
    documents,
    query: str):
        results = []

        requires_visual_analysis = self.query_requires_visual_analysis(query)

        print("========== MULTIMODAL QUERY ROUTER ==========")
        print(f"Query: {query}")
        print(f"Visual analysis required: {requires_visual_analysis}")
        print("==============================================")

        # =====================================================
        # Normal question
        # =====================================================

        if not requires_visual_analysis:

            for document in documents:
                results.append({
                    **document,
                    "vlm_analysis": None
                })

            return results

        # =====================================================
        # Default grounding result
        # =====================================================

        def empty_grounding():
            return {
                "found": False,
                "bbox": None,
                "position": None,
                "landmark": None
            }

        # =====================================================
        # Parse VLM response
        # =====================================================

        def parse_grounding_response(raw_result):

            if not raw_result:
                return empty_grounding()

            raw_result = raw_result.strip()

            # -------------------------------------------------
            # 1. Try JSON first
            # -------------------------------------------------

            VALID_POSITIONS = {
                "top-left", "top-center", "top-right",
                "middle-left", "middle-center", "middle-right",
                "bottom-left", "bottom-center", "bottom-right"
            }

            try:

                parsed = json.loads(raw_result)

                if isinstance(parsed, dict):

                    position = parsed.get("position")

                    if position not in VALID_POSITIONS:
                        position = None

                    return {
                        "found": parsed.get("found", False),
                        "bbox": parsed.get("bbox"),
                        "position": position,
                        "landmark": parsed.get("landmark")
                    }

            except json.JSONDecodeError:
                pass
            # -------------------------------------------------
            # 2. Fallback: parse natural language
            # -------------------------------------------------

            text = raw_result.lower()

            # -------------------------------------------------
            # Detect position
            # -------------------------------------------------

            position = None

            position_mapping = {

                "top-left": "top-left",
                "top left": "top-left",

                "top-center": "top-center",
                "top center": "top-center",

                "top-right": "top-right",
                "top right": "top-right",

                "middle-left": "middle-left",
                "middle left": "middle-left",

                "middle-center": "middle-center",
                "middle center": "middle-center",

                "middle-right": "middle-right",
                "middle right": "middle-right",

                "bottom-left": "bottom-left",
                "bottom left": "bottom-left",

                "bottom-center": "bottom-center",
                "bottom center": "bottom-center",

                "bottom-right": "bottom-right",
                "bottom right": "bottom-right"
            }

            for key, value in position_mapping.items():

                if key in text:
                    position = value
                    break

            # -------------------------------------------------
            # Arabic position detection
            # -------------------------------------------------

            if position is None:

                if "الجزء العلوي" in text or "أعلى" in text:
                    position = "top-center"

                elif "الجزء السفلي" in text or "أسفل" in text:
                    position = "bottom-center"

                elif "الجزء الأوسط" in text or "المنتصف" in text:
                    position = "middle-center"

            # -------------------------------------------------
            # Detect whether information was found
            # -------------------------------------------------

            found = True

            not_found_phrases = [
                "not visible",
                "not found",
                "cannot locate",
                "can't locate",
                "not present",
                "غير موجود",
                "غير ظاهر",
                "غير مرئي",
                "لا يظهر",
                "لا يمكن العثور"
            ]

            for phrase in not_found_phrases:

                if phrase in text:
                    found = False
                    break

            # -------------------------------------------------
            # Extract landmark
            # -------------------------------------------------

            landmark = None

            if "below" in text:
                landmark = "below the referenced element"

            elif "above" in text:
                landmark = "above the referenced element"

            elif "right of" in text:
                landmark = "to the right of the referenced element"

            elif "left of" in text:
                landmark = "to the left of the referenced element"

            # -------------------------------------------------
            # If we found visual location information
            # -------------------------------------------------

            if found and position:

                return {
                    "found": True,
                    "bbox": None,
                    "position": position,
                    "landmark": landmark
                }

            return empty_grounding()

        # =====================================================
        # Select image documents
        # =====================================================

        image_documents = [
            document
            for document in documents
            if document.get("image")
        ]

        # Only top 2
        image_documents = image_documents[:2]

        selected_document_ids = {
            document.get("chunk_id")
            for document in image_documents
        }

        print(
            f"[GROUNDING] Images available: "
            f"{len(image_documents)}"
        )

        analyzed_images = {}

        # =====================================================
        # Process documents
        # =====================================================

        for document in documents:

            image_base64 = document.get("image")

            if not image_base64:

                results.append({
                    **document,
                    "vlm_analysis": None
                })

                continue

            if document.get("chunk_id") not in selected_document_ids:

                results.append({
                    **document,
                    "vlm_analysis": None
                })

                continue

            file_id = document.get("file_id")
            page = document.get("page")

            image_key = (file_id, page)

            # =================================================
            # Reuse analysis for same image
            # =================================================

            if image_key in analyzed_images:

                grounding_result = analyzed_images[image_key]

            else:

                # =================================================
                # Simpler grounding prompt
                # =================================================

                prompt = f"""
            You are a visual location detector.

            Look at the document image.

            User question:
            {query}

            Find WHERE the requested information appears in the image.

            IMPORTANT:

            - You MUST inspect the image.
            - Do NOT answer the user's question.
            - Do NOT summarize.
            - Do NOT translate.
            - Do NOT repeat the OCR.
            - ONLY describe the visual location.

            Classify the location into exactly ONE of:

            top-left
            top-center
            top-right

            middle-left
            middle-center
            middle-right

            bottom-left
            bottom-center
            bottom-right

            Also mention the nearest visual landmark.

            OCR is only a hint:

            {document.get("text", "")}

            Return a SHORT answer.

            Example:

            top-center.
            Below the student label.

            Or:

            middle-center.
            Below the student label.

            If the information cannot be found:

            not found.
            """

                try:

                    raw_result = self.vlm_client.analyze_image_base64(
                        image_base64=image_base64,
                        prompt=prompt,
                        image_type="image/jpeg"
                    )

                    print("========== RAW GROUNDING ==========")
                    print(raw_result)
                    print("===================================")

                    grounding_result = parse_grounding_response(
                        raw_result
                    )

                except Exception as e:

                    print(
                        f"[GROUNDING] VLM failed for "
                        f"{file_id}: {e}"
                    )

                    grounding_result = empty_grounding()

                analyzed_images[image_key] = grounding_result

            # =================================================
            # Attach result
            # =================================================

            results.append({
                **document,
                "vlm_analysis": grounding_result
            })

        return results




    async def generate_multimodal_answer(
    self,
    documents,
    query: str
):
        """
        Generate the final answer from retrieved multimodal documents.

        Important:
        - Chunks from the same source file are grouped together.
        - Chunks are ordered by chunk_id so consecutive text can be reconstructed.
        - OCR/text is the primary source for factual answers.
        - Visual grounding is used only for spatial questions.
        """

        # ============================================================
        # 1. Group retrieved chunks by source
        # ============================================================

        source_groups = {}

        for document in documents:

            file_id = document.get("file_id")
            page = document.get("page")

            source_key = (file_id, page)

            if source_key not in source_groups:
                source_groups[source_key] = []

            source_groups[source_key].append(document)

        # ============================================================
        # 2. Build context
        # ============================================================

        context_parts = []

        for (file_id, page), source_documents in source_groups.items():

            # --------------------------------------------------------
            # Sort chunks by chunk_id
            # --------------------------------------------------------

            source_documents = sorted(
                source_documents,
                key=lambda d: (
                    d.get("chunk_id") is None,
                    d.get("chunk_id") or 0
                )
            )

            source_text_parts = []

            for document in source_documents:

                text = document.get("text", "")
                chunk_id = document.get("chunk_id")

                if not text:
                    continue

                source_text_parts.append(
                    f"[Chunk {chunk_id}]\n{text.strip()}"
                )

            if not source_text_parts:
                continue

            # --------------------------------------------------------
            # Combine chunks belonging to the same source
            # --------------------------------------------------------

            combined_text = "\n\n".join(source_text_parts)

            source_context = f"""
    Source File:
    {file_id}

    Page:
    {page}

    Retrieved Content:
    {combined_text}
    """

            context_parts.append(source_context)

        # ============================================================
        # 3. Add visual grounding separately
        # ============================================================

        seen_visual_sources = set()

        visual_parts = []

        for document in documents:

            grounding = document.get("vlm_analysis")

            if not grounding:
                continue

            file_id = document.get("file_id")
            page = document.get("page")

            visual_key = (file_id, page)

            if visual_key in seen_visual_sources:
                continue

            visual_parts.append(
                f"""
    Visual Grounding:
    Source File: {file_id}
    Page: {page}

    {json.dumps(
        grounding,
        ensure_ascii=False,
        indent=2
    )}
    """
            )

            seen_visual_sources.add(visual_key)

        # ------------------------------------------------------------
        # Add visual information only if available
        # ------------------------------------------------------------

        if visual_parts:
            context_parts.extend(visual_parts)

        # ============================================================
        # 4. Final context
        # ============================================================

        context = "\n\n==============================\n\n".join(
            context_parts
        )

        # ============================================================
        # 5. System prompt (Now loaded from templates)
        # ============================================================

        system_prompt = self.template_parser.get(
            "rag",
            "multimodal_system_prompt"
        )

        # ============================================================
        # 6. User prompt
        # ============================================================

        full_prompt = f"""
    Retrieved Context:

    {context}

    ==============================

    User Question:
    {query}

    ==============================

    Answer:
    """

        chat_history = [
            self.generation_client.construct_prompt(
                prompt=system_prompt,
                role=self.generation_client.enums.SYSTEM.value
            )
        ]

        # ============================================================
        # 7. Generate answer
        # ============================================================

        try:

            answer = self.generation_client.generate_text(
                prompt=full_prompt,
                chat_history=chat_history
            )

            return answer

        except Exception as e:

            print(
                f"Multimodal final answer generation failed: {e}"
            )

            return None

    async def prepare_rag_answer(
        self,
        project: Project,
        query: str,
        limit: int = 10,
        file_id: str = None,
        db_client=None
    ):
        """
        Steps 1-3 of answer_rag_question (retrieve, expand neighbors, build the
        prompt) WITHOUT calling the LLM. Used by the streaming endpoint.
        Returns None when nothing was retrieved.
        """

        t_start = time.perf_counter()

        retrieved_documents = await self.search_vector_db_collection(
            project=project,
            text=query,
            limit=limit,
            file_id=file_id,
            db_client=db_client
        )

        if not retrieved_documents:
            return None

        t_search = time.perf_counter()

        retrieved_documents = await self.expand_neighbors(
            retrieved_documents=retrieved_documents,
            db_client=db_client,
        )

        system_prompt = self.template_parser.get(
            "rag",
            "system_prompt"
        )

        merged_texts = self.merge_consecutive_chunks(retrieved_documents)

        documents_prompts = "\n".join([
            self.template_parser.get(
                "rag",
                "document_prompt",
                {
                    "doc_num": idx + 1,
                    "chunk_text": self.generation_client.process_text(text),
                }
            )
            for idx, text in enumerate(merged_texts)
        ])

        footer_prompt = self.template_parser.get(
            "rag",
            "footer_prompt",
            {
                "query": query
            }
        )

        chat_history = [
            self.generation_client.construct_prompt(
                prompt=system_prompt,
                role=self.generation_client.enums.SYSTEM.value,
            )
        ]

        full_prompt = "\n\n".join([
            documents_prompts,
            footer_prompt
        ])

        sources = []
        seen_sources = set()

        for doc in retrieved_documents:

            metadata = getattr(doc, "metadata", None) or {}

            file_name = (
                metadata.get("original_filename")
                or metadata.get("source")
                or metadata.get("file_id")
                or metadata.get("filename")
            )

            page = metadata.get("page")

            if not file_name:
                continue

            source_key = (file_name, page)

            if source_key in seen_sources:
                continue

            seen_sources.add(source_key)

            sources.append({
                "file_name": file_name,
                "page": page
            })

        print(
            f"[TIME] stream-prepare search+rerank={t_search - t_start:.2f}s "
            f"total={time.perf_counter() - t_start:.2f}s | "
            f"chunks={len(merged_texts)} prompt_chars={len(full_prompt)}",
            flush=True,
        )

        return {
            "full_prompt": full_prompt,
            "chat_history": chat_history,
            "contexts": list(merged_texts),
            "sources": sources,
        }

    async def answer_rag_question(
        self,
        project: Project,
        query: str,
        limit: int = 10,
        return_contexts: bool = False,
        file_id: str = None,
        db_client=None
    ):
        answer, full_prompt, chat_history = None, None, None

        t_start = time.perf_counter()

        # ============================================================
        # 1. Retrieve documents
        # ============================================================

        retrieved_documents = await self.search_vector_db_collection(
            project=project,
            text=query,
            limit=limit,
            file_id=file_id,
            db_client=db_client
        )

        t_search = time.perf_counter()

        if not retrieved_documents or len(retrieved_documents) == 0:

            if return_contexts:
                return (
                    answer,
                    full_prompt,
                    chat_history,
                    [],
                    []
                )

            return answer, full_prompt, chat_history

        retrieved_documents = await self.expand_neighbors(
            retrieved_documents=retrieved_documents,
            db_client=db_client,
        )

        t_neighbors = time.perf_counter()

        # ============================================================
        # 2. Construct LLM prompt
        # ============================================================

        system_prompt = self.template_parser.get(
            "rag",
            "system_prompt"
        )

        merged_texts = self.merge_consecutive_chunks(retrieved_documents)

        documents_prompts = "\n".join([
            self.template_parser.get(
                "rag",
                "document_prompt",
                {
                    "doc_num": idx + 1,
                    "chunk_text": self.generation_client.process_text(text),
                }
            )
            for idx, text in enumerate(merged_texts)
        ])

        footer_prompt = self.template_parser.get(
            "rag",
            "footer_prompt",
            {
                "query": query
            }
        )

        # ============================================================
        # 3. Construct generation prompts
        # ============================================================

        chat_history = [
            self.generation_client.construct_prompt(
                prompt=system_prompt,
                role=self.generation_client.enums.SYSTEM.value,
            )
        ]

        full_prompt = "\n\n".join([
            documents_prompts,
            footer_prompt
        ])

        t_prompt = time.perf_counter()

        # ============================================================
        # 4. Generate answer
        # ============================================================

        answer = await run_in_threadpool(
            self.generation_client.generate_text,
            prompt=full_prompt,
            chat_history=chat_history,
        )

        t_generate = time.perf_counter()

        print(
            f"[TIME] search+rerank={t_search - t_start:.2f}s "
            f"neighbors={t_neighbors - t_search:.2f}s "
            f"prompt_build={t_prompt - t_neighbors:.2f}s "
            f"generate={t_generate - t_prompt:.2f}s "
            f"total={t_generate - t_start:.2f}s | "
            f"chunks={len(merged_texts)} "
            f"prompt_chars={len(full_prompt)} "
            f"answer_chars={len(answer) if answer else 0}",
            flush=True,
        )

        # ============================================================
        # 5. Build contexts + sources
        # ============================================================

        if return_contexts:

            contexts = list(merged_texts)
            sources = []

            seen_sources = set()

            for doc in retrieved_documents:

                # ----------------------------------------------------
                # Source metadata
                # ----------------------------------------------------

                metadata = getattr(doc, "metadata", None) or {}

                file_name = (
                    metadata.get("original_filename")
                    or metadata.get("source")
                    or metadata.get("file_id")
                    or metadata.get("filename")
                )

                page = metadata.get("page")

                if not file_name:
                    continue

                source_key = (
                    file_name,
                    page
                )

                if source_key in seen_sources:
                    continue

                seen_sources.add(source_key)

                sources.append({
                    "file_name": file_name,
                    "page": page
                })

            return (
                answer,
                full_prompt,
                chat_history,
                contexts,
                sources
            )

        return answer, full_prompt, chat_history