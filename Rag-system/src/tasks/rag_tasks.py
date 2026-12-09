import asyncio
import logging
import os

from celery import states

from tasks.celery_app import celery_app
from tasks.worker_runtime import (
    create_worker_runtime,
    close_worker_runtime,
)
from services.storage.S3StorageService import S3StorageService
from controllers import ProjectController, ProcessController, NLPController
from controllers.VideoController import VideoController
from models.ProjectModel import ProjectModel
from models.AssetModel import AssetModel
from models.ChunkModel import ChunkModel
from models.db_schemes import DataChunk
from models.enums.AssetTypeEnum import AssetTypeEnum

logger = logging.getLogger("rag.worker")


async def _ensure_local_asset(asset, project_id: int):
    project_path = ProjectController().get_project_path(
        project_id=project_id
    )
    local_path = os.path.join(project_path, asset.asset_name)

    config = asset.asset_config or {}
    s3_key = config.get("s3_key")

    if s3_key and not os.path.isfile(local_path):
        storage = S3StorageService()
        await storage.adownload_file(s3_key, local_path)

    return local_path


async def _process_and_index(
    project_id: int,
    chunk_size: int = 1200,
    overlap_size: int = 200,
    do_reset: bool = False,
    file_id: str | None = None,
):
    if file_id and do_reset:
        raise ValueError(
            "do_reset cannot be used when processing a single file."
        )

    runtime = await create_worker_runtime()

    try:
        project_model = await ProjectModel.create_instance(
            db_client=runtime.db_client
        )
        project = await project_model.get_project_or_create_one(
            project_id=project_id
        )

        asset_model = await AssetModel.create_instance(
            db_client=runtime.db_client
        )
        if file_id:
            selected_asset = await asset_model.get_asset_record(
                asset_project_id=project.project_id,
                asset_name=file_id,
            )
            assets = [selected_asset] if selected_asset else []
        else:
            assets = await asset_model.get_all_project_assets(
                asset_project_id=project.project_id,
                asset_type=AssetTypeEnum.FILE.value,
            )

        if not assets:
            raise ValueError("No uploaded files were found for this project.")

        chunk_model = await ChunkModel.create_instance(
            db_client=runtime.db_client
        )

        nlp = NLPController(
            vectordb_client=runtime.vectordb_client,
            generation_client=runtime.generation_client,
            embedding_client=runtime.embedding_client,
            reranker_client=runtime.reranker_client,
            template_parser=runtime.template_parser,
        )

        collection_name = nlp.create_collection_name(
            project_id=project.project_id
        )

        if do_reset:
            await runtime.vectordb_client.delete_collection(
                collection_name=collection_name
            )
            await chunk_model.delete_chunks_by_project_id(
                project_id=project.project_id
            )

        processor = ProcessController(project_id=project_id)
        processed_files = 0
        inserted_chunks = 0
        failed_files = []

        for asset in assets:
            try:
                await _ensure_local_asset(asset, project_id)

                original_filename = (
                    (asset.asset_config or {}).get("original_filename")
                    or asset.asset_name
                )

                documents = processor.get_file_content(
                    file_id=asset.asset_name,
                    original_filename=original_filename,
                )

                if not documents:
                    failed_files.append(asset.asset_name)
                    continue

                for document in documents:
                    if document.metadata is None:
                        document.metadata = {}
                    document.metadata["original_filename"] = original_filename

                chunks = processor.process_file_content(
                    file_content=documents,
                    file_id=asset.asset_name,
                    chunk_size=chunk_size,
                    overlap_size=overlap_size,
                )

                if not chunks:
                    failed_files.append(asset.asset_name)
                    continue

                records = [
                    DataChunk(
                        chunk_text=chunk.page_content,
                        chunk_metadata=chunk.metadata,
                        chunk_order=index + 1,
                        chunk_project_id=project.project_id,
                        chunk_asset_id=asset.asset_id,
                    )
                    for index, chunk in enumerate(chunks)
                ]

                inserted_chunks += await chunk_model.insert_many_chunks(
                    chunks=records
                )
                processed_files += 1

            except Exception:
                logger.exception(
                    "Failed processing asset %s",
                    asset.asset_name,
                )
                failed_files.append(asset.asset_name)

        if processed_files == 0:
            raise RuntimeError(
                f"No files were processed successfully. Failed: {failed_files}"
            )

        await runtime.vectordb_client.create_collection(
            collection_name=collection_name,
            embedding_size=runtime.embedding_client.embedding_size,
            do_reset=do_reset,
        )

        page_no = 1
        indexed_chunks = 0

        while True:
            page_chunks = await chunk_model.get_project_chunks(
                project_id=project.project_id,
                page_no=page_no,
            )

            if not page_chunks:
                break

            chunk_ids = [chunk.chunk_id for chunk in page_chunks]

            inserted = await nlp.index_into_vector_db(
                project=project,
                chunks=page_chunks,
                chunks_ids=chunk_ids,
            )

            if not inserted:
                raise RuntimeError(
                    f"Vector indexing failed on page {page_no}."
                )

            indexed_chunks += len(page_chunks)
            page_no += 1

        return {
            "success": True,
            "project_id": project_id,
            "processed_files": processed_files,
            "inserted_chunks": inserted_chunks,
            "indexed_chunks": indexed_chunks,
            "failed_files": failed_files,
            "collection_name": collection_name,
        }

    finally:
        await close_worker_runtime(runtime)


@celery_app.task(
    bind=True,
    name="rag.process_and_index",
    acks_late=True,
)
def process_and_index_task(
    self,
    project_id: int,
    chunk_size: int = 1200,
    overlap_size: int = 200,
    do_reset: bool = False,
    file_id: str | None = None,
):
    try:
        self.update_state(
            state="STARTED",
            meta={"stage": "processing", "project_id": project_id},
        )
        return asyncio.run(
            _process_and_index(
                project_id=project_id,
                chunk_size=chunk_size,
                overlap_size=overlap_size,
                do_reset=do_reset,
                file_id=file_id,
            )
        )
    except Exception as exc:
        logger.exception("Document processing job failed.")
        self.update_state(
            state=states.FAILURE,
            meta={"error": str(exc), "project_id": project_id},
        )
        raise


async def _ingest_video(
    project_id: int,
    video_url: str,
    provider: str,
    language: str | None,
    chunk_size: int,
    chunk_overlap: int,
):
    runtime = await create_worker_runtime()

    try:
        controller = VideoController(
            db_client=runtime.db_client,
            vectordb_client=runtime.vectordb_client,
            embedding_client=runtime.embedding_client,
            generation_client=runtime.generation_client,
            reranker_client=runtime.reranker_client,
            template_parser=runtime.template_parser,
        )

        return await controller.ingest_video(
            project_id=project_id,
            video_url=video_url,
            provider=provider,
            language=language,
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
        )

    finally:
        await close_worker_runtime(runtime)


@celery_app.task(
    bind=True,
    name="rag.ingest_video",
    acks_late=True,
)
def ingest_video_task(
    self,
    project_id: int,
    video_url: str,
    provider: str = "youtube",
    language: str | None = None,
    chunk_size: int = 1200,
    chunk_overlap: int = 200,
):
    try:
        self.update_state(
            state="STARTED",
            meta={"stage": "video_ingestion", "project_id": project_id},
        )
        return asyncio.run(
            _ingest_video(
                project_id=project_id,
                video_url=video_url,
                provider=provider,
                language=language,
                chunk_size=chunk_size,
                chunk_overlap=chunk_overlap,
            )
        )
    except Exception as exc:
        logger.exception("Video ingestion job failed.")
        self.update_state(
            state=states.FAILURE,
            meta={"error": str(exc), "project_id": project_id},
        )
        raise
