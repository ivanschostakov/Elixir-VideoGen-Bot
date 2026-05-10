import asyncio
import hashlib
import logging
import os
import tempfile

from pathlib import Path
from urllib.parse import quote, urlparse
from uuid import uuid4

import google.auth
from google.auth.exceptions import DefaultCredentialsError
from google.auth.transport.requests import AuthorizedSession
from google.genai import Client, types
from google.genai.errors import APIError
from google.genai.types import GeneratedVideo, GenerateVideosOperation

from config import GOOGLE_CLOUD_LOCATION, GOOGLE_CLOUD_PROJECT_ID, TELEGRAM_SAFE_UPLOAD_BYTES, VEO_OPERATION_TIMEOUT_SECONDS, VIDEOS_MEDIA_DIR
from src.flow.run_schemas import (
    ContinuityLedger,
    RenderUnit,
    RenderUnitKind,
    ScenePlan,
    SceneQualityCheck,
    SceneRun,
    VeoPlanRun,
    VeoReferenceImageInput,
    VeoRenderPlan,
    VeoRenderRequest,
    VeoSceneGenerationMode,
    VeoSegmentArtifact, VeoSceneSpeechMode,
)
from src.flow.vertex_errors import format_vertex_policy_error

logger = logging.getLogger(__name__)
VEO_MAX_REFERENCE_IMAGES = 3


class AsyncFlow:
    def __init__(self, project: str | None = GOOGLE_CLOUD_PROJECT_ID, location: str | None = GOOGLE_CLOUD_LOCATION, model: str = "veo-3.1-generate-001"):
        self.__project = project
        self.__location = location
        self.__model = model
        self.__client: Client | None = None
        self.__credentials = None
        self.__resolved_project: str | None = None
        self.__client_lock = asyncio.Lock()
        self.last_plan_segments_dir: Path | None = None
        self.last_plan_run: VeoPlanRun | None = None

    async def _get_client(self) -> Client:
        if self.__client is not None: return self.__client
        async with self.__client_lock:
            if self.__client is not None: return self.__client

            try: credentials, discovered_project = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
            except DefaultCredentialsError as e: raise RuntimeError("Не настроена авторизация Vertex. Выполните `gcloud auth application-default login` или задайте `GOOGLE_APPLICATION_CREDENTIALS`.") from e

            project = self.__project or discovered_project
            if not project: raise RuntimeError("Не настроен проект GCP. Задайте `GOOGLE_CLOUD_PROJECT_ID`.")
            if not self.__location: raise RuntimeError("Не настроен регион GCP. Задайте `GOOGLE_CLOUD_LOCATION`.")

            self.__credentials = credentials
            self.__resolved_project = project
            self.__client = Client(vertexai=True, project=project, location=self.__location)
            logger.info("Initialized Vertex Veo client for project=%s location=%s model=%s", project, self.__location, self.__model)
            return self.__client

    def _describe_api_error(self, error: APIError) -> RuntimeError:
        project = self.__resolved_project or self.__project or "<unknown-project>"
        message = (error.message or str(error)).strip()
        policy_message = format_vertex_policy_error(error.details, fallback_message=message)

        if error.code == 401 or error.status == "UNAUTHENTICATED":
            details = [
                f"Не удалось пройти авторизацию Veo для project `{project}` в location `{self.__location}`.",
                "Учетные данные из `GOOGLE_APPLICATION_CREDENTIALS` не дают валидный OAuth-токен.",
                "Повторно выполните `gcloud auth application-default login` и перезапустите приложение.",
                "Если используете service account, убедитесь, что `GOOGLE_APPLICATION_CREDENTIALS` указывает на JSON этого service account, а не на устаревший ADC-файл пользователя.",
                "Проверить ADC отдельно можно командой `gcloud auth application-default print-access-token`.",
                f"Исходное сообщение API: {message}",
            ]
            return RuntimeError(" ".join(details))

        if policy_message: return RuntimeError(policy_message)

        if error.code == 403 and error.status == "PERMISSION_DENIED":
            details = [f"Доступ к Veo для модели `{self.__model}` запрещен в project `{project}` и location `{self.__location}`."]
            if "aiplatform.endpoints.predict" in message: details.append("Выдайте principal из ADC роль `roles/aiplatform.user` или другую роль, в которую входит `aiplatform.endpoints.predict`.")
            if f"publishers/google/models/{self.__model}" in message: details.append(f"Если в организации включены allowlist-ограничения Model Garden, разрешите `publishers/google/models/{self.__model}:predict`.")
            details.append("Если вы вошли через `gcloud auth application-default login`, убедитесь, что этот Google-аккаунт имеет доступ к целевому проекту.")
            details.append(f"Исходное сообщение API: {message}")
            return RuntimeError(" ".join(details))

        return RuntimeError(f"Ошибка генерации Gemini/Veo ({error.code} {error.status}): {message}")

    def _describe_operation_error(self, operation_error: dict[str, object] | None) -> RuntimeError:
        payload = operation_error or {}
        message = str(payload.get("message") or "").strip()
        policy_message = format_vertex_policy_error(payload, fallback_message=message)
        if policy_message: return RuntimeError(policy_message)

        code = payload.get("code")
        status = payload.get("status")
        if message and code and status: return RuntimeError(f"Ошибка генерации Gemini/Veo ({code} {status}): {message}")
        if message: return RuntimeError(f"Ошибка генерации Gemini/Veo: {message}")
        return RuntimeError(f"Ошибка генерации Gemini/Veo: {payload}")

    @staticmethod
    def _parse_gcs_uri(uri: str) -> tuple[str, str]:
        parsed = urlparse(uri)
        if parsed.scheme != "gs" or not parsed.netloc: raise ValueError(f"Неподдерживаемый GCS URI: {uri}")
        object_name = parsed.path.lstrip("/")

        if not object_name: raise ValueError(f"В GCS URI отсутствует путь к объекту: {uri}")
        return parsed.netloc, object_name

    @staticmethod
    def _prompt_preview(prompt: str, limit: int = 160) -> str:
        normalized = " ".join((prompt or "").split())
        if len(normalized) <= limit: return normalized
        return normalized[:limit - 3] + "..."

    @staticmethod
    def _extract_rai_media_filtered_reasons(operation: GenerateVideosOperation) -> tuple[str, ...]:
        reasons: list[str] = []
        for payload in (getattr(operation, "response", None), getattr(operation, "result", None)):
            items = getattr(payload, "rai_media_filtered_reasons", None) or []
            for item in items:
                reason = str(item or "").strip()
                if reason and reason not in reasons: reasons.append(reason)
        return tuple(reasons)

    def _download_video_uri_sync(self, uri: str) -> bytes:
        if self.__credentials is None: raise RuntimeError("Google credentials не инициализированы. Сначала вызовите `_get_client()`.")

        session = AuthorizedSession(self.__credentials)

        if uri.startswith("gs://"):
            bucket, object_name = self._parse_gcs_uri(uri)
            object_path = quote(object_name, safe="")
            url = f"https://storage.googleapis.com/download/storage/v1/b/{quote(bucket, safe='')}/o/{object_path}?alt=media"
        elif uri.startswith("https://") or uri.startswith("http://"): url = uri
        else: raise RuntimeError(f"Неподдерживаемая схема URI для скачивания видео: {uri}")

        response = session.get(url, timeout=180)
        if response.status_code >= 400:
            body = response.text[-1000:] if getattr(response, "text", None) else ""
            raise RuntimeError(f"Не удалось скачать сгенерированное видео ({response.status_code}) по адресу `{uri}`: {body}")
        return response.content

    async def _ensure_generated_video_downloaded(self, generated: GeneratedVideo) -> bytes | None:
        video = getattr(generated, "video", None)
        if video is None: return None

        video_bytes = getattr(video, "video_bytes", None)
        if video_bytes: return video_bytes

        uri = getattr(video, "uri", None)
        if not uri: return None

        await self._get_client()
        video_bytes = await asyncio.to_thread(self._download_video_uri_sync, uri)
        video.video_bytes = video_bytes
        return video_bytes

    async def wait_for_operation(self, operation: GenerateVideosOperation, poll_interval_sec: float = 3.0, timeout_sec: float | None = VEO_OPERATION_TIMEOUT_SECONDS) -> GenerateVideosOperation:
        client = await self._get_client()
        operation_name = getattr(operation, "name", None) or "<unknown-operation>"
        deadline = None
        loop = asyncio.get_running_loop()
        started_at = loop.time()
        if timeout_sec is not None and timeout_sec > 0: deadline = started_at + float(timeout_sec)

        logger.info("Waiting for Veo operation %s timeout_sec=%s", operation_name, timeout_sec)
        while not operation.done:
            remaining = None if deadline is None else deadline - loop.time()
            if remaining is not None and remaining <= 0: raise RuntimeError(f"Veo operation `{operation_name}` did not finish within {timeout_sec:g} seconds.")

            sleep_for = poll_interval_sec if remaining is None else min(poll_interval_sec, max(0.0, remaining))
            await asyncio.sleep(sleep_for)

            remaining = None if deadline is None else deadline - loop.time()
            if remaining is not None and remaining <= 0: raise RuntimeError(f"Veo operation `{operation_name}` did not finish within {timeout_sec:g} seconds.")

            try:
                if remaining is None: operation = await client.aio.operations.get(operation=operation)
                else: operation = await asyncio.wait_for(client.aio.operations.get(operation=operation), timeout=remaining)
            except asyncio.TimeoutError as exc: raise RuntimeError(f"Veo operation `{operation_name}` did not finish within {timeout_sec:g} seconds.") from exc
        logger.info("Veo operation %s completed in %.1fs", operation_name, loop.time() - started_at)
        return operation

    @staticmethod
    async def _run_ffmpeg(*args: str) -> tuple[int, bytes]:
        try: process = await asyncio.create_subprocess_exec("ffmpeg", *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        except FileNotFoundError as e: raise RuntimeError("`ffmpeg` не установлен или недоступен в PATH") from e
        _, stderr = await process.communicate()
        return process.returncode or 0, stderr

    @staticmethod
    async def _run_ffprobe(*args: str) -> tuple[int, bytes, bytes]:
        try: process = await asyncio.create_subprocess_exec("ffprobe", *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        except FileNotFoundError as e: raise RuntimeError("`ffprobe` не установлен или недоступен в PATH") from e
        stdout, stderr = await process.communicate()
        return process.returncode or 0, stdout, stderr

    async def _extract_frame_from_video_bytes(self, video_bytes: bytes, *, at_seconds: float | None = None, last: bool = False) -> bytes:
        with tempfile.TemporaryDirectory(prefix="veo_frame_") as tmp_dir:
            tmp_path = Path(tmp_dir)
            input_path = tmp_path / "segment.mp4"
            output_path = tmp_path / "frame.png"
            input_path.write_bytes(video_bytes)
            if last:
                code, stderr = await self._run_ffmpeg("-y", "-sseof", "-0.05", "-i", str(input_path), "-frames:v", "1", str(output_path))
                if code != 0 or not output_path.exists() or output_path.stat().st_size == 0: code, stderr = await self._run_ffmpeg("-y", "-i", str(input_path), "-vf", "reverse", "-frames:v", "1", str(output_path))

            else:
                ffmpeg_args: list[str] = ["-y"]
                if at_seconds is not None and at_seconds > 0: ffmpeg_args.extend(["-ss", f"{at_seconds:.3f}"])
                ffmpeg_args.extend(["-i", str(input_path), "-frames:v", "1", str(output_path)])
                code, stderr = await self._run_ffmpeg(*ffmpeg_args)

            if code != 0 or not output_path.exists() or output_path.stat().st_size == 0:
                err_text = stderr.decode(errors="ignore")[-1000:]
                raise RuntimeError(f"Не удалось извлечь кадр через ffmpeg: {err_text}")

            return output_path.read_bytes()

    async def probe_video_duration_seconds(self, video_bytes: bytes) -> float | None:
        with tempfile.TemporaryDirectory(prefix="veo_probe_") as tmp_dir:
            tmp_path = Path(tmp_dir)
            input_path = tmp_path / "segment.mp4"
            input_path.write_bytes(video_bytes)
            return await self.probe_video_duration_seconds_from_path(input_path)

    async def probe_video_duration_seconds_from_path(self, video_path: str | Path) -> float | None:
        code, stdout, _ = await self._run_ffprobe(
            "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(video_path),
        )
        if code != 0: return None
        try: return max(0.0, float(stdout.decode().strip()))
        except ValueError: return None

    async def probe_video_dimensions_from_path(self, video_path: str | Path) -> tuple[int, int] | None:
        code, stdout, _ = await self._run_ffprobe(
            "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "stream=width,height",
            "-of", "csv=p=0:s=x",
            str(video_path),
        )
        if code != 0: return None
        raw = stdout.decode().strip()
        if "x" not in raw: return None
        try: width, height = (int(part) for part in raw.split("x", maxsplit=1))
        except ValueError: return None
        if width <= 0 or height <= 0: return None
        return width, height

    async def probe_video_dimensions(self, video_bytes: bytes) -> tuple[int, int] | None:
        with tempfile.TemporaryDirectory(prefix="veo_probe_") as tmp_dir:
            tmp_path = Path(tmp_dir)
            input_path = tmp_path / "segment.mp4"
            input_path.write_bytes(video_bytes)
            return await self.probe_video_dimensions_from_path(input_path)

    @staticmethod
    def _resolution_for_dimensions(dimensions: tuple[int, int] | None) -> str | None:
        if dimensions is None: return None
        width, height = dimensions
        normalized = tuple(sorted((width, height)))
        if normalized == (720, 1280): return "720p"
        if normalized == (1080, 1920): return "1080p"
        return None

    @staticmethod
    def _aspect_ratio_for_dimensions(dimensions: tuple[int, int] | None) -> str | None:
        if dimensions is None: return None
        width, height = dimensions
        if width <= 0 or height <= 0: return None
        if width * 16 == height * 9: return "9:16" if width < height else "16:9"
        return None

    async def _align_extension_config_to_source_video(self, config: types.GenerateVideosConfig, source_video_bytes: bytes) -> None:
        try: dimensions = await self.probe_video_dimensions(source_video_bytes)
        except RuntimeError as exc: logger.warning("Could not inspect source video dimensions for Veo extension request: %s", exc); return
        if dimensions is None: return

        width, height = dimensions
        matched_resolution = self._resolution_for_dimensions(dimensions)
        matched_aspect_ratio = self._aspect_ratio_for_dimensions(dimensions)

        if matched_resolution and config.resolution != matched_resolution:
            logger.info(
                "Aligning Veo extension resolution with source video dimensions %sx%s: %s -> %s",
                width,
                height,
                getattr(config, "resolution", None),
                matched_resolution,
            )
            config.resolution = matched_resolution

        if matched_aspect_ratio and config.aspect_ratio != matched_aspect_ratio:
            logger.info(
                "Aligning Veo extension aspect ratio with source video dimensions %sx%s: %s -> %s",
                width,
                height,
                getattr(config, "aspect_ratio", None),
                matched_aspect_ratio,
            )
            config.aspect_ratio = matched_aspect_ratio

    @staticmethod
    def _ffmpeg_kbits(bits_per_second: int) -> str:
        return f"{max(1, bits_per_second // 1000)}k"

    @staticmethod
    def _even_size(value: int) -> int:
        return max(2, value - (value % 2))

    @classmethod
    def _scale_args_for_max_edge(cls, dimensions: tuple[int, int] | None, max_edge: int | None) -> list[str]:
        if dimensions is None or max_edge is None or max_edge <= 0: return []
        width, height = dimensions
        if max(width, height) <= max_edge: return []
        if width >= height:
            scaled_width = max_edge
            scaled_height = cls._even_size(round(height * (max_edge / width)))

        else:
            scaled_height = max_edge
            scaled_width = cls._even_size(round(width * (max_edge / height)))

        return ["-vf", f"scale={scaled_width}:{scaled_height}"]

    async def compress_video_to_size(self, video_path: str | Path, *, target_size_bytes: int = TELEGRAM_SAFE_UPLOAD_BYTES) -> Path:
        source_path = Path(video_path)
        if not source_path.exists(): raise RuntimeError(f"Видеофайл не существует: {source_path}")
        source_size = source_path.stat().st_size
        if source_size <= target_size_bytes: return source_path
        logger.info("Compressing video for Telegram: path=%s size_bytes=%s target_bytes=%s", source_path, source_size, target_size_bytes)

        duration = await self.probe_video_duration_seconds_from_path(source_path)
        if duration is None or duration <= 0: raise RuntimeError(f"Не удалось определить длительность видео для сжатия под Telegram: {source_path}")

        dimensions = await self.probe_video_dimensions_from_path(source_path)
        out_path = source_path.with_name(f"{source_path.stem}.telegram.mp4")
        attempts = (
            {"budget_ratio": 0.94, "max_edge": None},
            {"budget_ratio": 0.88, "max_edge": None},
            {"budget_ratio": 0.82, "max_edge": 1280},
            {"budget_ratio": 0.74, "max_edge": 960},
        )

        last_error: str | None = None
        for attempt in attempts:
            budget_bits = int(target_size_bytes * attempt["budget_ratio"] * 8)
            total_bitrate = max(180_000, int(budget_bits / duration))

            if total_bitrate <= 300_000: audio_bitrate = 48_000
            elif total_bitrate <= 500_000: audio_bitrate = 64_000
            elif total_bitrate <= 900_000: audio_bitrate = 80_000
            else: audio_bitrate = 96_000

            video_bitrate = total_bitrate - audio_bitrate - 24_000
            if video_bitrate <= 120_000:
                video_bitrate = 120_000
                audio_bitrate = max(32_000, total_bitrate - video_bitrate)

            maxrate = max(video_bitrate, int(video_bitrate * 1.12))
            bufsize = max(video_bitrate * 2, 240_000)
            scale_args = self._scale_args_for_max_edge(dimensions, attempt["max_edge"])

            with tempfile.TemporaryDirectory(prefix="veo_telegram_pass_") as tmp_dir:
                passlog = str(Path(tmp_dir) / "ffmpeg2pass")

                first_pass_args = [
                    "-y",
                    "-i", str(source_path),
                    "-map", "0:v:0",
                    *scale_args,
                    "-c:v", "libx264",
                    "-preset", "medium",
                    "-b:v", self._ffmpeg_kbits(video_bitrate),
                    "-maxrate", self._ffmpeg_kbits(maxrate),
                    "-bufsize", self._ffmpeg_kbits(bufsize),
                    "-pix_fmt", "yuv420p",
                    "-pass", "1",
                    "-passlogfile", passlog,
                    "-an",
                    "-f", "null",
                    os.devnull,
                ]
                code, stderr = await self._run_ffmpeg(*first_pass_args)
                if code != 0:
                    last_error = stderr.decode(errors="ignore")[-1500:]
                    logger.warning("ffmpeg first-pass compression failed for %s (budget_ratio=%s max_edge=%s): %s", source_path, attempt["budget_ratio"], attempt["max_edge"], last_error)
                    continue

                second_pass_args = [
                    "-y",
                    "-i", str(source_path),
                    "-map", "0:v:0",
                    "-map", "0:a?",
                    *scale_args,
                    "-c:v", "libx264",
                    "-preset", "medium",
                    "-b:v", self._ffmpeg_kbits(video_bitrate),
                    "-maxrate", self._ffmpeg_kbits(maxrate),
                    "-bufsize", self._ffmpeg_kbits(bufsize),
                    "-pix_fmt", "yuv420p",
                    "-pass", "2",
                    "-passlogfile", passlog,
                    "-c:a", "aac",
                    "-b:a", self._ffmpeg_kbits(audio_bitrate),
                    "-movflags", "+faststart",
                    str(out_path),
                ]
                code, stderr = await self._run_ffmpeg(*second_pass_args)
                if code != 0 or not out_path.exists() or out_path.stat().st_size == 0:
                    last_error = stderr.decode(errors="ignore")[-1500:]
                    logger.warning("ffmpeg second-pass compression failed for %s (budget_ratio=%s max_edge=%s): %s", source_path, attempt["budget_ratio"], attempt["max_edge"], last_error)
                    continue

            if out_path.stat().st_size <= target_size_bytes:
                logger.info("Compressed video for Telegram: source=%s output=%s size_bytes=%s", source_path, out_path, out_path.stat().st_size)
                return out_path
            last_error = f"Compressed file is still too large: {out_path.stat().st_size} bytes"
            logger.warning("%s", last_error)

        logger.error("Failed to compress video for Telegram: path=%s target_bytes=%s last_error=%s", source_path, target_size_bytes, last_error or "неизвестная ошибка")
        raise RuntimeError(
            "Не удалось сжать видео до лимита Telegram. "
            f"Цель={target_size_bytes} байт, исходный размер={source_size} байт. "
            f"Последняя ошибка: {last_error or 'неизвестная ошибка'}"
        )

    async def prepare_video_for_telegram(self, video_path: str | Path, *, target_size_bytes: int = TELEGRAM_SAFE_UPLOAD_BYTES) -> Path:
        path = Path(video_path)
        if not path.exists(): raise RuntimeError(f"Видеофайл не существует: {path}")
        if path.stat().st_size <= target_size_bytes: return path
        return await self.compress_video_to_size(path, target_size_bytes=target_size_bytes)

    async def extract_first_frame_png(self, video_bytes: bytes) -> bytes:
        return await self._extract_frame_from_video_bytes(video_bytes, at_seconds=0.0)

    async def extract_mid_frame_png(self, video_bytes: bytes) -> bytes:
        duration = await self.probe_video_duration_seconds(video_bytes)
        if duration is None or duration <= 0.2: return await self.extract_first_frame_png(video_bytes)
        return await self._extract_frame_from_video_bytes(video_bytes, at_seconds=max(0.0, duration * 0.5))

    async def extract_last_frame_png(self, video_bytes: bytes) -> bytes:
        return await self._extract_frame_from_video_bytes(video_bytes, last=True)

    @staticmethod
    def _build_prompt_with_references(prompt: str, reference_images: list[VeoReferenceImageInput] | None = None) -> str:
        if not reference_images: return prompt

        lines = [prompt.strip(), "", "Reference images to follow:"]
        for index, reference in enumerate(reference_images, start=1):
            lines.append(f"- {reference.prompt_directive(index)}")
        lines.append("Use the attached reference images faithfully whenever they are relevant in this shot.")
        return "\n".join(lines).strip()

    @staticmethod
    def _compatible_reference_images(reference_images: list[VeoReferenceImageInput] | None) -> list[VeoReferenceImageInput]:
        if not reference_images: return []
        result: list[VeoReferenceImageInput] = []
        seen: set[tuple[str, str]] = set()
        for reference in reference_images:
            digest = hashlib.sha256(reference.image_bytes).hexdigest()
            key = (digest, reference.reference_type.value)
            if key in seen: continue
            seen.add(key)
            result.append(reference)
            if len(result) >= VEO_MAX_REFERENCE_IMAGES: break
        return result

    async def concat_video_paths(self, video_paths: list[str | Path], output_path: str | Path) -> Path:
        normalized_paths = [Path(path) for path in video_paths if Path(path).exists()]
        if not normalized_paths: raise RuntimeError("Нет сгенерированных сегментов для склейки.")

        out_path = Path(output_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        logger.info("Concatenating %s Veo video part(s) into %s", len(normalized_paths), out_path)

        with tempfile.TemporaryDirectory(prefix="veo_concat_") as tmp_dir:
            list_path = Path(tmp_dir) / "concat.txt"
            concat_lines: list[str] = []
            for path in normalized_paths:
                escaped_path = str(path).replace("'", "'\\''")
                concat_lines.append(f"file '{escaped_path}'\n")
            list_path.write_text("".join(concat_lines), encoding="utf-8")

            code, stderr = await self._run_ffmpeg("-y", "-f", "concat", "-safe", "0", "-i", str(list_path), "-c", "copy", str(out_path))
            if code == 0 and out_path.exists() and out_path.stat().st_size > 0: return out_path

            logger.warning("Stream-copy concat failed for %s, retrying with audio-preserving re-encode", out_path)
            code, stderr = await self._run_ffmpeg(
                "-y",
                "-f", "concat",
                "-safe", "0",
                "-i", str(list_path),
                "-c:v", "libx264",
                "-pix_fmt", "yuv420p",
                "-c:a", "aac",
                "-movflags", "+faststart",
                str(out_path),
            )
            if code != 0 or not out_path.exists() or out_path.stat().st_size == 0:
                err_text = stderr.decode(errors="ignore")[-2000:]
                logger.error("Failed to concatenate Veo videos into %s: %s", out_path, err_text)
                raise RuntimeError(f"Не удалось склеить видео Veo через ffmpeg: {err_text}")

        logger.info("Concatenated Veo segments into %s", out_path)
        return out_path

    async def _generate_one(self, request: VeoRenderRequest, poll_interval_sec: float = 3.0, start_image_png: bytes | None = None, reference_images: list[VeoReferenceImageInput] | None = None, source_video_bytes: bytes | None = None) -> list[GeneratedVideo] | None:
        client = await self._get_client()
        requested_duration = 7 if source_video_bytes is not None else 8
        request.config.duration_seconds = requested_duration
        request.config.number_of_videos = 1
        request.config.generate_audio = True
        config = request.to_gemini_config(duration_seconds=requested_duration)
        if source_video_bytes is not None: await self._align_extension_config_to_source_video(config, source_video_bytes)
        effective_reference_images = self._compatible_reference_images(reference_images) if start_image_png is None and source_video_bytes is None else None
        if reference_images and effective_reference_images is not None and len(effective_reference_images) != len(reference_images):
            logger.warning("Adjusted Veo reference image list for API compatibility: requested=%s sent=%s", len(reference_images), len(effective_reference_images))
        if effective_reference_images: config.reference_images = [reference.to_gemini_reference_image() for reference in effective_reference_images]
        info_config = config.model_dump(exclude={"reference_images"})
        info_config["reference_images_count"] = len(effective_reference_images or [])
        info_config["uses_start_image"] = start_image_png is not None
        info_config["uses_source_video"] = source_video_bytes is not None
        logger.info(
            "Starting Veo generation: model=%s prompt_length=%s uses_start_image=%s uses_source_video=%s reference_images=%s",
            self.__model,
            len((request.prompt or "").strip()),
            start_image_png is not None,
            source_video_bytes is not None,
            len(effective_reference_images or []),
        )
        logger.info("Veo generation config: %s", info_config)
        logger.info("Veo prompt preview: %s", self._prompt_preview(request.prompt))
        prompt = self._build_prompt_with_references(request.prompt, effective_reference_images)

        try:
            if source_video_bytes is not None: operation = await client.aio.models.generate_videos(model=self.__model, prompt=prompt, video=types.Video(video_bytes=source_video_bytes, mime_type="video/mp4"), config=config)
            elif start_image_png is None: operation = await client.aio.models.generate_videos(model=self.__model, prompt=prompt, config=config)
            else: operation = await client.aio.models.generate_videos(model=self.__model, prompt=prompt, image=types.Image(image_bytes=start_image_png, mime_type="image/png"), config=config)
        except TypeError:
            logger.info("Retrying Veo request with GenerateVideosSource fallback")
            source = types.GenerateVideosSource(prompt=prompt, image=types.Image(image_bytes=start_image_png, mime_type="image/png") if start_image_png is not None else None, video=types.Video(video_bytes=source_video_bytes, mime_type="video/mp4") if source_video_bytes is not None else None)
            operation = await client.aio.models.generate_videos(model=self.__model, source=source, config=config)
        except APIError as e:
            logger.warning("Veo API error during generation: code=%s status=%s message=%s", e.code, e.status, e.message or str(e))
            raise self._describe_api_error(e) from e

        operation = await self.wait_for_operation(operation, poll_interval_sec=poll_interval_sec)
        if operation.error:
            logger.warning("Veo operation returned error payload: %s", operation.error)
            raise self._describe_operation_error(operation.error)
        rai_media_filtered_reasons = self._extract_rai_media_filtered_reasons(operation)
        if operation.result is None or not operation.result.generated_videos:
            logger.warning("Veo operation completed without generated videos: prompt_preview=%s has_response=%s has_result=%s", self._prompt_preview(request.prompt), operation.response is not None, operation.result is not None)
            logger.info("Empty Veo operation payload: response=%r result=%r", operation.response, operation.result)
            policy_message = format_vertex_policy_error(*rai_media_filtered_reasons)
            if policy_message: raise RuntimeError(policy_message)
            if rai_media_filtered_reasons: raise RuntimeError("\n".join(rai_media_filtered_reasons))
            return None
        logger.info("Veo generation completed with %s video(s)", len(operation.result.generated_videos))
        return operation.result.generated_videos

    async def _build_segment_artifact(self, *, request: VeoRenderRequest, segment_videos: list[GeneratedVideo], segment_index: int, out_dir: Path, scene_id: str | None = None, unit_kind: RenderUnitKind = RenderUnitKind.SHOT) -> VeoSegmentArtifact:
        primary_video_path: Path | None = None
        primary_generated: GeneratedVideo | None = None
        primary_video_bytes: bytes | None = None
        for variant_idx, generated in enumerate(segment_videos, start=1):
            video_bytes = await self._ensure_generated_video_downloaded(generated)
            if not generated.video or not video_bytes:
                logger.warning("Skipping empty Veo segment variant: segment=%s variant=%s", segment_index, variant_idx)
                continue
            saved_path = out_dir / f"segment_{segment_index:02d}_variant_{variant_idx:02d}.mp4"
            saved_path.write_bytes(video_bytes)
            if primary_generated is None:
                primary_generated = generated
                primary_video_bytes = video_bytes
                primary_video_path = saved_path

        missing_primary_video = primary_generated is None or primary_video_bytes is None or primary_video_path is None
        if missing_primary_video: raise RuntimeError("Gemini/Veo вернул варианты видео без доступных для скачивания байтов")
        if not primary_generated.video: raise RuntimeError("Gemini/Veo вернул сегмент без видеообъекта")

        first_frame_png = await self.extract_first_frame_png(primary_video_bytes)
        mid_frame_png = await self.extract_mid_frame_png(primary_video_bytes)
        last_frame_png = await self.extract_last_frame_png(primary_video_bytes)
        duration = await self.probe_video_duration_seconds(primary_video_bytes)

        artifact = VeoSegmentArtifact(
            segment_index=segment_index,
            request=request,
            primary_generated=primary_generated,
            primary_video_path=primary_video_path,
            first_frame_png=first_frame_png,
            mid_frame_png=mid_frame_png,
            last_frame_png=last_frame_png,
            scene_id=scene_id,
            unit_kind=unit_kind,
            duration_seconds=duration,
        )
        logger.info("Generated Veo segment artifact: segment=%s variants=%s primary_path=%s", segment_index, len(segment_videos), primary_video_path)
        return artifact

    async def generate_segment_artifact(self, request: VeoRenderRequest, *, segment_index: int = 1, poll_interval_sec: float = 3.0, start_image_png: bytes | None = None, reference_images: list[VeoReferenceImageInput] | None = None, segments_dir: str | Path | None = None, source_video_bytes: bytes | None = None, scene_id: str | None = None, unit_kind: RenderUnitKind = RenderUnitKind.SHOT) -> VeoSegmentArtifact:
        out_dir = Path(segments_dir) if segments_dir is not None else (VIDEOS_MEDIA_DIR / uuid4().hex)
        out_dir.mkdir(parents=True, exist_ok=True)
        logger.info(
            "Generating Veo segment artifact: segment=%s uses_start_image=%s uses_source_video=%s reference_images=%s output_dir=%s scene_id=%s unit_kind=%s",
            segment_index,
            start_image_png is not None,
            source_video_bytes is not None,
            len(reference_images or []),
            out_dir,
            scene_id,
            unit_kind.value,
        )
        segment_videos = await self._generate_one(
            request=request,
            poll_interval_sec=poll_interval_sec,
            start_image_png=start_image_png,
            reference_images=reference_images,
            source_video_bytes=source_video_bytes,
        )
        if not segment_videos: logger.warning("Veo returned no videos for segment %s", segment_index); raise RuntimeError("Gemini/Veo не вернул ни одного видео для этого шота")
        return await self._build_segment_artifact(
            request=request,
            segment_videos=segment_videos,
            segment_index=segment_index,
            out_dir=out_dir,
            scene_id=scene_id,
            unit_kind=unit_kind,
        )

    async def generate_scene_base(self, scene: ScenePlan, *, poll_interval_sec: float = 3.0, start_image_png: bytes | None = None, reference_images: list[VeoReferenceImageInput] | None = None, segments_dir: str | Path | None = None, unit_kind: RenderUnitKind = RenderUnitKind.BASE, unit_index: int = 1) -> RenderUnit:
        if scene.base_request is None: raise RuntimeError(f"У сцены {scene.scene_id} отсутствует base_request")
        artifact = await self.generate_segment_artifact(
            request=scene.base_request.model_copy(deep=True),
            segment_index=unit_index,
            poll_interval_sec=poll_interval_sec,
            start_image_png=start_image_png,
            reference_images=reference_images,
            segments_dir=segments_dir,
            scene_id=scene.scene_id,
            unit_kind=unit_kind,
        )
        return RenderUnit(scene_id=scene.scene_id, unit_index=unit_index, kind=unit_kind, artifact=artifact)

    async def extend_scene_clip(self, scene: ScenePlan, current_video_path: str | Path, *, unit_index: int, poll_interval_sec: float = 3.0, reference_images: list[VeoReferenceImageInput] | None = None, segments_dir: str | Path | None = None) -> RenderUnit:
        if scene.extension_request is None: raise RuntimeError(f"У сцены {scene.scene_id} отсутствует extension_request")
        source_video_bytes = Path(current_video_path).read_bytes()
        artifact = await self.generate_segment_artifact(
            request=scene.extension_request.model_copy(deep=True),
            segment_index=unit_index,
            poll_interval_sec=poll_interval_sec,
            reference_images=reference_images,
            segments_dir=segments_dir,
            source_video_bytes=source_video_bytes,
            scene_id=scene.scene_id,
            unit_kind=RenderUnitKind.EXTENSION,
        )
        return RenderUnit(scene_id=scene.scene_id, unit_index=unit_index, kind=RenderUnitKind.EXTENSION, artifact=artifact)

    async def score_scene_consistency(self, scene: ScenePlan, render_units: list[RenderUnit], continuity_ledger: ContinuityLedger | None = None) -> SceneQualityCheck:
        issues: list[str] = []
        same_voice: bool | None = True if scene.speech_mode is not VeoSceneSpeechMode.SPEAKING else None
        if scene.speech_mode is VeoSceneSpeechMode.SPEAKING:
            if scene.voice_lock is None:
                issues.append("voice lock missing for speaking scene")
                same_voice = False
            elif not scene.voice_lock.locked_lines and scene.dialogue_lines:
                issues.append("voice lock does not preserve exact dialogue lines")
                same_voice = False
            else: same_voice = True

        same_face: bool | None = True if scene.continuity_anchors else None
        if scene.speech_mode is VeoSceneSpeechMode.SPEAKING and not scene.continuity_anchors: issues.append("continuity anchors missing for speaking scene")

        same_location: bool | None = True if any("location" in anchor.lower() or "interior" in anchor.lower() or "exterior" in anchor.lower() for anchor in scene.continuity_anchors) else None
        style_match: bool | None = True if continuity_ledger and continuity_ledger.style_anchors else None
        lip_sync_ok: bool | None = None if scene.speech_mode is VeoSceneSpeechMode.SPEAKING else True

        no_extra_people_or_objects: bool | None = None
        requests = scene.flattened_requests()
        if requests and any("extra people" in (request.config.negative_prompt or "").lower() or "extra objects" in (request.config.negative_prompt or "").lower() for request in requests): no_extra_people_or_objects = True
        if scene.generation_mode is VeoSceneGenerationMode.EXTENSION_CHAIN and scene.target_duration_sec > 8 and scene.extension_request is None: issues.append("extension request missing for extension chain scene")
        if not render_units: issues.append("scene produced no render units")

        return SceneQualityCheck(
            same_voice=same_voice,
            same_face=same_face,
            same_location=same_location,
            style_match=style_match,
            lip_sync_ok=lip_sync_ok,
            no_extra_people_or_objects=no_extra_people_or_objects,
            issues=issues,
        )

    async def generate_scene_run(self, scene: ScenePlan, *, scene_index: int, poll_interval_sec: float = 3.0, start_image_png: bytes | None = None, reference_images: list[VeoReferenceImageInput] | None = None, segments_dir: str | Path | None = None, continuity_ledger: ContinuityLedger | None = None) -> SceneRun:
        out_dir = Path(segments_dir) if segments_dir is not None else (VIDEOS_MEDIA_DIR / uuid4().hex / scene.scene_id)
        out_dir.mkdir(parents=True, exist_ok=True)
        render_units: list[RenderUnit] = []

        if scene.generation_mode is VeoSceneGenerationMode.SHOT_CHAIN:
            previous_last_frame_png = start_image_png
            for unit_index, request in enumerate(scene.shot_requests, start=1):
                artifact = await self.generate_segment_artifact(
                    request=request.model_copy(deep=True),
                    segment_index=unit_index,
                    poll_interval_sec=poll_interval_sec,
                    start_image_png=previous_last_frame_png,
                    reference_images=reference_images,
                    segments_dir=out_dir,
                    scene_id=scene.scene_id,
                    unit_kind=RenderUnitKind.SHOT,
                )
                render_units.append(RenderUnit(scene_id=scene.scene_id, unit_index=unit_index, kind=RenderUnitKind.SHOT, artifact=artifact))
                previous_last_frame_png = artifact.last_frame_png

            if len(render_units) == 1: approved_video_path = render_units[0].artifact.primary_video_path
            else:
                approved_video_path = await self.concat_video_paths(
                    [unit.artifact.primary_video_path for unit in render_units],
                    out_dir / f"{scene.scene_id}_scene.mp4",
                )
        else:
            current_unit = await self.generate_scene_base(
                scene,
                poll_interval_sec=poll_interval_sec,
                start_image_png=start_image_png,
                reference_images=reference_images,
                segments_dir=out_dir,
                unit_index=1,
            )
            render_units.append(current_unit)
            finished_block_paths: list[Path] = []
            current_block_path = current_unit.artifact.primary_video_path
            current_block_duration = await self.probe_video_duration_seconds_from_path(current_block_path) or 8.0
            total_duration = current_block_duration

            while total_duration < scene.target_duration_sec:
                next_index = len(render_units) + 1
                if current_block_duration > 30.0:
                    finished_block_paths.append(current_block_path)
                    current_unit = await self.generate_scene_base(
                        scene,
                        poll_interval_sec=poll_interval_sec,
                        start_image_png=current_unit.artifact.last_frame_png,
                        reference_images=reference_images,
                        segments_dir=out_dir,
                        unit_kind=RenderUnitKind.ROLLOVER,
                        unit_index=next_index,
                    )
                    render_units.append(current_unit)
                    current_block_path = current_unit.artifact.primary_video_path
                    current_block_duration = await self.probe_video_duration_seconds_from_path(current_block_path) or 8.0
                else:
                    current_unit = await self.extend_scene_clip(
                        scene,
                        current_block_path,
                        unit_index=next_index,
                        poll_interval_sec=poll_interval_sec,
                        reference_images=reference_images,
                        segments_dir=out_dir,
                    )
                    render_units.append(current_unit)
                    current_block_path = current_unit.artifact.primary_video_path
                    current_block_duration = await self.probe_video_duration_seconds_from_path(current_block_path) or (current_block_duration + 7.0)

                durations = await asyncio.gather(
                    *[self.probe_video_duration_seconds_from_path(path) for path in [*finished_block_paths, current_block_path]]
                )
                total_duration = sum(duration or 0.0 for duration in durations)

            final_block_paths = [*finished_block_paths, current_block_path]
            if len(final_block_paths) == 1: approved_video_path = final_block_paths[0]
            else: approved_video_path = await self.concat_video_paths(final_block_paths, out_dir / f"{scene.scene_id}_scene.mp4")

        approved_video_bytes = approved_video_path.read_bytes()
        approved_first_frame_png = await self.extract_first_frame_png(approved_video_bytes)
        approved_last_frame_png = await self.extract_last_frame_png(approved_video_bytes)
        qa_report = await self.score_scene_consistency(scene, render_units, continuity_ledger=continuity_ledger)
        return SceneRun(
            scene_index=scene_index,
            scene=scene,
            render_units=render_units,
            approved_video_path=approved_video_path,
            approved_first_frame_png=approved_first_frame_png,
            approved_last_frame_png=approved_last_frame_png,
            qa_report=qa_report,
        )

    async def generate_plan_run(self, plan: VeoRenderPlan, poll_interval_sec: float = 3.0, reference_images: list[VeoReferenceImageInput] | None = None) -> VeoPlanRun:
        all_segments: list[GeneratedVideo] = []
        segment_artifacts: list[VeoSegmentArtifact] = []
        scene_runs: list[SceneRun] = []
        segments_dir = VIDEOS_MEDIA_DIR / uuid4().hex
        segments_dir.mkdir(parents=True, exist_ok=True)
        self.last_plan_segments_dir = segments_dir
        logger.info("Generating Veo plan run: scenes=%s reference_images=%s output_dir=%s", len(plan.scenes), len(reference_images or []), segments_dir)

        ledger = ContinuityLedger()
        for scene_index, scene in enumerate(plan.scenes, start=1):
            logger.info("Generating Veo scene %s/%s scene_id=%s mode=%s", scene_index, len(plan.scenes), scene.scene_id, scene.generation_mode.value)
            scene_run = await self.generate_scene_run(
                scene,
                scene_index=scene_index,
                poll_interval_sec=poll_interval_sec,
                start_image_png=ledger.last_approved_frame_png,
                reference_images=reference_images,
                segments_dir=segments_dir / scene.scene_id,
                continuity_ledger=ledger,
            )
            scene_runs.append(scene_run)
            for render_unit in scene_run.render_units:
                segment_artifacts.append(render_unit.artifact)
                all_segments.append(render_unit.artifact.primary_generated)
            ledger.last_approved_frame_png = scene_run.approved_last_frame_png
            ledger.previous_scene_id = scene.scene_id
            ledger.previous_approved_mode = scene.generation_mode
            ledger.previous_approved_seed = scene.seed
            ledger.scene_boundary_frames[scene.scene_id] = scene_run.approved_last_frame_png
            for anchor in scene.continuity_anchors:
                if anchor not in ledger.location_anchors: ledger.location_anchors.append(anchor)

        run = VeoPlanRun(plan=plan, segments_dir=segments_dir, segments=segment_artifacts, generated_videos=all_segments, scene_runs=scene_runs)
        self.last_plan_run = run
        logger.info("Completed Veo plan run: generated_scenes=%s/%s generated_units=%s", len(scene_runs), len(plan.scenes), len(segment_artifacts))
        return run
