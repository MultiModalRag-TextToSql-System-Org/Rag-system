from types import SimpleNamespace

from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

from helpers.config import get_settings
from stores.llm.LLMProviderFactory import LLMProviderFactory
from stores.vectordb.VectorDBProviderFactory import VectorDBProviderFactory
from stores.reranker.RerankerProviderFactory import RerankerProviderFactory
from stores.llm.templates.template_parser import TemplateParser


async def create_worker_runtime():
    settings = get_settings()

    postgres_conn = (
        f"postgresql+asyncpg://{settings.POSTGRES_USERNAME}:"
        f"{settings.POSTGRES_PASSWORD}@{settings.POSTGRES_HOST}:"
        f"{settings.POSTGRES_PORT}/{settings.POSTGRES_MAIN_DATABASE}"
    )

    engine = create_async_engine(postgres_conn)
    db_client = sessionmaker(
        engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    try:
        llm_factory = LLMProviderFactory(settings)

        generation_client = llm_factory.create(
            provider=settings.GENERATION_BACKEND
        )
        generation_client.set_generation_model(
            model_id=settings.GENERATION_MODEL_ID
        )

        embedding_client = llm_factory.create(
            provider=settings.EMBEDDING_BACKEND
        )
        embedding_client.set_embedding_model(
            model_id=settings.EMBEDDING_MODEL_ID,
            embedding_size=settings.EMBEDDING_MODEL_SIZE,
        )

        vectordb_factory = VectorDBProviderFactory(
            config=settings,
            db_client=db_client,
        )
        vectordb_client = vectordb_factory.create(
            provider=settings.VECTOR_DB_BACKEND
        )
        await vectordb_client.connect()

        reranker_client = RerankerProviderFactory.create(
            provider=settings.RERANKER_PROVIDER,
            model_id=settings.RERANKER_MODEL_ID,
        )

        template_parser = TemplateParser(
            language=settings.PRIMARY_LANG,
            default_language=settings.DEFAULT_LANG,
        )

        return SimpleNamespace(
            settings=settings,
            db_engine=engine,
            db_client=db_client,
            generation_client=generation_client,
            embedding_client=embedding_client,
            vectordb_client=vectordb_client,
            reranker_client=reranker_client,
            template_parser=template_parser,
        )

    except Exception:
        await engine.dispose()
        raise


async def close_worker_runtime(runtime):
    try:
        await runtime.vectordb_client.disconnect()
    finally:
        await runtime.db_engine.dispose()
