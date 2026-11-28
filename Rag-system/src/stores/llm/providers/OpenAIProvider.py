from ..LLMInterface import LLMInterface
from ..LLMEnums import OpenAIEnums
from langfuse.openai import OpenAI
import logging
from typing import List, Union


class OpenAIProvider(LLMInterface):

    def __init__(
        self,
        api_key: str,
        api_url: str = None,
        default_input_max_characters: int = 1000,
        default_generation_max_output_tokens: int = 1000,
        default_generation_temperature: float = 0.1,
        generation_timeout: float = 3600.0,
    ):

        self.api_key = api_key
        self.api_url = api_url

        self.default_input_max_characters = default_input_max_characters
        self.default_generation_max_output_tokens = (
            default_generation_max_output_tokens
        )
        self.default_generation_temperature = (
            default_generation_temperature
        )

        self.generation_model_id = None

        self.embedding_model_id = None
        self.embedding_size = None
        self.generation_timeout = generation_timeout


        client_kwargs = {
            "api_key": self.api_key,
            "timeout": self.generation_timeout,
            "max_retries": 2,
        }
        if self.api_url and self.api_url.strip():
            client_kwargs["base_url"] = self.api_url

        self.client = OpenAI(**client_kwargs)

        self.enums = OpenAIEnums
        self.logger = logging.getLogger(__name__)

    def set_generation_model(self, model_id: str):
        self.generation_model_id = model_id

    def set_embedding_model(
        self,
        model_id: str,
        embedding_size: int
    ):
        self.embedding_model_id = model_id
        self.embedding_size = embedding_size

    def process_text(self, text: str):
        return text[:self.default_input_max_characters].strip()

    def generate_text(
        self,
        prompt: str,
        chat_history: list = None,
        max_output_tokens: int = None,
        temperature: float = None
    ):

        if not self.client:
            self.logger.error("OpenAI client was not set")
            return None

        if not self.generation_model_id:
            self.logger.error(
                "Generation model for OpenAI was not set"
            )
            return None

        # IMPORTANT:
        # Never use a mutable list as a default argument.
        # Every independent generation request must start
        # with its own chat history unless one is explicitly provided.
        if chat_history is None:
            chat_history = []
        else:
            # Protect caller's list from mutation.
            chat_history = list(chat_history)

        max_output_tokens = (
            max_output_tokens
            if max_output_tokens is not None
            else self.default_generation_max_output_tokens
        )

        temperature = (
            temperature
            if temperature is not None
            else self.default_generation_temperature
        )

        chat_history.append(
            self.construct_prompt(
                prompt=prompt,
                role=OpenAIEnums.USER.value
            )
        )

        response = self.client.chat.completions.create(
            model=self.generation_model_id,
            messages=chat_history,
            max_tokens=max_output_tokens,
            temperature=temperature
        )

        if (
            not response
            or not response.choices
            or len(response.choices) == 0
            or not response.choices[0].message
        ):
            self.logger.error(
                "Error while generating text with OpenAI"
            )
            return None

        return response.choices[0].message.content

    def generate_text_stream(
        self,
        prompt: str,
        chat_history: list = None,
        max_output_tokens: int = None,
        temperature: float = None
    ):
        """Yields the answer piece by piece (used by the streaming endpoint)."""

        if not self.client:
            raise RuntimeError("OpenAI client was not set")

        if not self.generation_model_id:
            raise RuntimeError("Generation model for OpenAI was not set")

        chat_history = list(chat_history) if chat_history else []

        max_output_tokens = (
            max_output_tokens
            if max_output_tokens is not None
            else self.default_generation_max_output_tokens
        )

        temperature = (
            temperature
            if temperature is not None
            else self.default_generation_temperature
        )

        chat_history.append(
            self.construct_prompt(
                prompt=prompt,
                role=OpenAIEnums.USER.value
            )
        )

        stream = self.client.chat.completions.create(
            model=self.generation_model_id,
            messages=chat_history,
            max_tokens=max_output_tokens,
            temperature=temperature,
            stream=True,
        )

        for chunk in stream:
            if not chunk.choices:
                continue
            piece = chunk.choices[0].delta.content
            if piece:
                yield piece

    def embed_text(
        self,
        text: Union[str, List[str]],
        document_type: str = None
    ):

        if not self.client:
            self.logger.error("OpenAI client was not set")
            return None

        if isinstance(text, str):
            text = [text]

        if not self.embedding_model_id:
            self.logger.error(
                "Embedding model for OpenAI was not set"
            )
            return None

        response = self.client.embeddings.create(
            model=self.embedding_model_id,
            input=text,
        )

        if (
            not response
            or not response.data
            or len(response.data) == 0
            or not response.data[0].embedding
        ):
            self.logger.error(
                "Error while embedding text with OpenAI"
            )
            return None

        return [rec.embedding for rec in response.data]

    def construct_prompt(
        self,
        prompt: str,
        role: str
    ):
        return {
            "role": role,
            "content": prompt,
        }