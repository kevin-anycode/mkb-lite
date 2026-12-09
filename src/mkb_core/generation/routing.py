"""问答引擎路由：云端模型优先，未启用或调用失败时回落本机。"""

from __future__ import annotations

import logging

from mkb_core.domain.errors import MkbError
from mkb_core.generation.client import GenerationClient
from mkb_core.service.cloud_model import CloudModelService

_LOGGER = logging.getLogger(__name__)


class RoutingGenerationClient:
    """按云端配置在“云端 / 本机”两个引擎间选择。

    云端已启用且配置完整时优先走云端；任何云端失败（网络、鉴权、限频）
    都自动回落本机模型，保证问答始终有答案。最近一次实际使用的引擎记录在
    :attr:`last_engine`；云端失败时 :attr:`last_cloud_error` 保留用户可读
    的原因供界面提示，云端成功或未尝试云端时为 None。
    """

    def __init__(self, local: GenerationClient, cloud: CloudModelService) -> None:
        self._local = local
        self._cloud = cloud
        self.last_engine = "local"
        self.last_cloud_error: str | None = None

    def complete(self, system: str, user: str, timeout_s: float) -> str:
        cloud_client = self._cloud.build_client(timeout_seconds=timeout_s)
        if cloud_client is not None:
            try:
                answer: str = cloud_client.complete(system, user, timeout_s)
                self.last_engine = "cloud"
                self.last_cloud_error = None
                return answer
            except MkbError as error:
                self.last_cloud_error = str(error)
                _LOGGER.warning("云端模型调用失败，回落本机模型。", exc_info=True)
            except Exception:
                self.last_cloud_error = "云端模型服务暂时无法访问。"
                _LOGGER.warning("云端模型调用失败，回落本机模型。", exc_info=True)
            finally:
                cloud_client.close()
        self.last_engine = "local"
        return self._local.complete(system, user, timeout_s)
