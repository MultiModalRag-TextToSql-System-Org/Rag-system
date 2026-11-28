from .RerankerEnums import RerankerEnums
from helpers.config import get_settings


class RerankerProviderFactory:

    @staticmethod
    def create(provider: str, model_id: str):

        if provider == RerankerEnums.COHERE.value:
            from .providers.CohereRerankerProvider import CohereRerankerProvider
            return CohereRerankerProvider(
                api_key=get_settings().COHERE_API_KEY,
                default_model_id=model_id,
            )

        if provider == RerankerEnums.HUGGINGFACE.value:
            from .providers.HuggingFaceRerankerProvider import HuggingFaceRerankerProvider
            return HuggingFaceRerankerProvider(default_model_id=model_id)

        raise ValueError(f"Unsupported reranker provider: {provider}")