import base64
import logging
from io import BytesIO
from pathlib import Path

from PIL import Image
from langfuse.openai import OpenAI

from ..VLMInterface import VLMInterface
from ..VLMEnums import VLMEnums
from helpers.config import Settings


class OpenAIVLMProvider(VLMInterface):

    MAX_IMAGE_SIDE = 2048

    def __init__(self, config: Settings):
        self.config = config

        self.default_input_max_characters = config.INPUT_DEFAULT_MAX_CHARACTERS
        self.default_generation_max_output_tokens = config.VLM_DEFAULT_MAX_OUTPUT_TOKENS
        self.default_generation_temperature = config.VLM_DEFAULT_TEMPERATURE
        self.generation_model_id = None

        client_kwargs = {
            "api_key": config.OPENAI_API_KEY,
            "timeout": config.GENERATION_TIMEOUT,
            "max_retries": 2,
        }
        api_url = getattr(config, "OPENAI_API_URL", None)
        if api_url and api_url.strip():
            client_kwargs["base_url"] = api_url

        self.client = OpenAI(**client_kwargs)
        self.enums = VLMEnums
        self.logger = logging.getLogger(__name__)

    def set_generation_model(self, model_id: str):
        self.generation_model_id = model_id

    def process_text(self, text: str):
        return text[: self.default_input_max_characters].strip()

    def analyze_image(self, image_path: str, prompt: str,
                      max_output_tokens: int = None, temperature: float = None):
        try:
            image_base64 = self._image_to_base64(image_path)
            return self.analyze_image_base64(
                image_base64=image_base64,
                prompt=prompt,
                image_type="image/png",
                max_output_tokens=max_output_tokens,
                temperature=temperature,
            )
        except Exception as e:
            self.logger.error(f"Error while processing image: {e}")
            return None

    def analyze_image_base64(self, image_base64: str, prompt: str,
                             image_type: str = "image/png",
                             max_output_tokens: int = None, temperature: float = None):
        if not self.generation_model_id:
            self.logger.error("VLM generation model was not set")
            return None

        max_output_tokens = (
            max_output_tokens if max_output_tokens is not None
            else self.default_generation_max_output_tokens
        )
        temperature = (
            temperature if temperature is not None
            else self.default_generation_temperature
        )

        try:
            response = self.client.chat.completions.create(
                model=self.generation_model_id,
                messages=[{
                    "role": "user",
                    "content": [
                        {"type": "text", "text": self.process_text(prompt)},
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:{image_type};base64,{image_base64}",
                                "detail": "high"
                            }
                        },
                    ],
                }],
                max_tokens=max_output_tokens,
                temperature=temperature,
            )

            if not response or not response.choices or not response.choices[0].message:
                self.logger.error("Error while analyzing image with OpenAI VLM")
                return None

            content = response.choices[0].message.content
            return content.strip() if content else None

        except Exception as e:
            self.logger.error(f"Error while analyzing image with OpenAI VLM: {e}")
            return None

    def _image_to_base64(self, image_path: str):
        image_path = Path(image_path)
        if not image_path.exists():
            raise FileNotFoundError(f"Image not found: {image_path}")

        with Image.open(image_path) as image:
            if getattr(image, "is_animated", False):
                image.seek(0)
            if image.mode not in ("RGB", "RGBA"):
                image = image.convert("RGBA")

            image.thumbnail((self.MAX_IMAGE_SIDE, self.MAX_IMAGE_SIDE))

            buffer = BytesIO()
            image.save(buffer, format="PNG")
            return base64.b64encode(buffer.getvalue()).decode("utf-8")