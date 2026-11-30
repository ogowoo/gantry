# -*- coding: utf-8 -*-
"""protocol.py — Copilot 直连通道的 SignalR 聊天协议常量与解析。

协议来源：copilot.com 跑在 Microsoft 365 Copilot 栈上，聊天是一个 SignalR
（JSON hub 协议）WebSocket：

    wss://substrate.office.com/m365Copilot/Chathub/<oid>@<tenant>?access_token=…

记录是 JSON + ``\\x1e`` 分隔符：

    -> {"protocol":"json","version":1}      握手
    <- {}
    -> {"type":6}                           ping
    -> {"type":4,"target":"chat","invocationId":"0","arguments":[CHAT_ARGUMENT]}
    <- {"type":1,"target":"update","arguments":[{"messages":[...]}]}      首块
    <- {"type":1,"target":"update","arguments":[{"writeAtCursor":"..."}]} 增量
    <- {"type":2,"invocationId":"0","item":{...,"result":{"value":"Success"}}}
    <- {"type":3,"invocationId":"0"}         完成

会话 id 由客户端选（新 UUID）；继续会话就是复用它。
本文件移植自 sums001/Windows-Copilot-API 的 copilot/protocol.py（MIT，
抓取自 copilot.com 实况会话）；微软改协议时需要重新抓包更新。
"""
from __future__ import annotations

import json
import time
from datetime import datetime

CHATHUB_URL = "wss://substrate.office.com/m365Copilot/Chathub/{oid}@{tenant}"
# 个人微软账号（MSA）走 MSA tenant 路由
MSA_TENANT = "84df9e7f-e9f6-40af-b435-aaaaaaaaaaaa"
RECORD_SEPARATOR = "\x1e"

# ── 认证：chat token 由 copilot.com 的 MSAL broker 签发 ──
TOKEN_URL = ("https://login.microsoftonline.com/"
             "9188040d-6c67-4c5b-b112-36a304b66dad/oauth2/v2.0/token")
CHAT_CLIENT_ID = "c0ab8ce9-e9a0-42e7-b064-33d422df41f1"
CHAT_REDIRECT_URI = "brk-multihub://outlook.office.com"
BROKER_CLIENT_ID = "4765445b-32c6-49b0-83e6-1d93765276ca"
BROKER_REDIRECT_URI = "https://copilot.com/spalanding"
CHAT_SCOPE = "https://substrate.office.com/sydney/v2/.default openid profile offline_access"
TOKEN_ORIGIN = "https://copilot.com"   # SPA refresh token 只能跨域兑换

# ── socket query（除每回合 id 与 token 外的固定参数）──
HUB_PARAMS = {
    "source": '"officeweb"',
    "product": "Office",
    "agentHost": "Bizchat.FullScreen",
    "licenseType": "Free",
    "isEdu": "false",
    "agent": "web",
    "scenario": "OfficeWebFreeConsumerCopilot",
}

# 网页客户端在 socket URL 上带的特性开关，原样回放
VARIANTS = (
    "EnableMcpServerWidgets,feature.EnableMcpServerWidgets,feature.EnableImageGenSystemCapacityThrottled,"
    "feature.EnableLuForChatCIQ,feature.enableChatCIQPlugin,EnableRequestPlugins,feature.EnableSensitivityLabels,"
    "feature.EnableCloudflareTurnstileValidation,EnableUnsupportedUrlDetector,feature.IsCustomEngineCopilotEnabled,"
    "feature.bizchatfluxv3,feature.enablechatpages,feature.enableCodeCanvas,feature.turnOnWorkTabRecommendation,"
    "feature.turnOnDARecommendation,feature.IsStreamingModeInChatRequestEnabled,IncludeSourceAttributionsConcise,"
    "SkipPublishEmptyMessage,feature.EnableDeduplicatingSourceAttributions,feature.IsCitationsReferencesOutputEnabled,"
    "feature.enableDeltaStreamingForReferences,feature.enableIncludeReferencesInDeltaResponse,"
    "feature.enablereferencesforagents,feature.EnableCodeInterpreterConversion,cdxcipreviewmsg,"
    "Enable3PActionProgressMessages,feature.enableClientWebRtc,feature.cwcfluxv3fe,feature.cwcfluxv3fem,"
    "feature.EnableReferencesListCompleteSignal,feature.analyst_agent_parity,feature.StorageMessageSplitDisabled,"
    "SingletonEnvOn,cdxenablefccinmainline,cdxenablefccinresearcher,EnableComposeWidget,"
    "feature.EnableResearcherTodoListObserver,feature.EnableResearcherTodoObserverSlim,feature.EnableResearchSteering,"
    "feature.EnableResearcherTodoSummarizerPacing,agt_researcheragent_enableMemoryRead,"
    "cdxweb_search_citations_answer_cards,agt_bizchat_enableEmailListSdlCard,agt_bizchat_enableEmailHeroSdlCard,"
    "cdxnews_sdl_card,agt_bizchat_enableImageListSdlCard,agt_webagent_enableImageListSdlCard,cdximage_sdl_card,"
    "agt_bizchat_enableMeetingListSdlCard,agt_bizchat_enableMeetingHeroSdlCard,cdxshopping_berry_answer_card_msa,"
    "enable_sdl_widgets,feature.EnableShoppingCashback,agt_module_enableModelDrivenUX,"
    "agt_webagent_enableGenUIHtmlRendering,agt_module_skipGenuiRunIfNoToolWidgets,"
    "unitab_msa_enableEducationLearningTool,skds_msa_EnableGlobalIndex,feature.EnableConversationActions,"
    "feature.cwcallowedos,feature.EnableMergingPureDeltas,feature.disabledisallowedmsgs,"
    "feature.enableCitationsForSynthesisData,feature.EnableConversationShareApis,"
    "feature.EnableConversationShareApisForMsa,feature.EnableAmsArtifactsInShare,"
    "feature.EnableShareTypeLookupOnRedeem,feature.EnableShareTokenIdInContentApi,feature.EnableGoodbyeDrainGate,"
    "feature.enableGenerateGraphicArtOptionsSet,cdximagen,feature.EnableUpdatedUXForConfirmationDialog,"
    "cdxenablerenderforisocomp,feature.EnableDesignEditorImageGrounding,feature.EnableDesignerEditor,"
    "feature.EnableSkipRehydrationForSpeCIdImages,feature.sourcescontrolmainline,feature.sourcescontrolmainlineal,"
    "rich_responses,feature.EnableBase64DataInMessageAnnotations,feature.EnableSkipEmittingMessageOnFlush,"
    "feature.EnableRemoveEmptySourceAttributions,feature.EnableRemoveStreamingMode"
)

OPTIONS_SETS = [
    "update_textdoc_response_after_streaming", "enable_search_result_progress_messages", "cwc_flux_image",
    "cwc_code_interpreter", "cwc_code_interpreter_amsfix", "enable_msa_user", "cwcgptv", "gptvnorm2048",
    "pdnascan", "cwc_code_interpreter_citation_fix", "code_interpreter_interactive_charts",
    "code_interpreter_matplotlib_patching", "cwc_fileupload_odb", "update_memory_plugin",
    "add_custom_instructions", "cwc_flux_v3", "flux_v3_progress_messages", "enable_batch_token_processing",
    "enable_gg_gpt", "enable_inferred_memory_read", "cwc_table_context", "flux_v3_references",
    "flux_v3_references_entities", "flux_v3_references_ci", "add_filestore_filetype",
    "flux_v3_image_gen_enable_story", "rich_responses", "web_search_citations_answer_cards",
]

ALLOWED_MESSAGE_TYPES = [
    "Chat", "Suggestion", "InternalSearchQuery", "Disengaged", "InternalLoaderMessage", "Progress",
    "GeneratedCode", "RenderCardRequest", "AdsQuery", "SemanticSerp", "GenerateContentQuery",
    "GenerateGraphicArt", "SearchQuery", "ConfirmationCard", "AuthError", "DeveloperLogs", "TriggerPlugin",
    "HintInvocation", "MemoryUpdate", "EndOfRequest", "TriggerConfirmation", "ResumeInvokeAction",
    "ResumeUserInputRequest", "TriggerUserInputRequest", "EscapeHatch", "TriggerPluginAuth",
    "ResumePluginAuth", "SideBySide", "ReferencesListComplete", "SwitchRespondingEndpoint",
]


def _client_info(session_id: str) -> dict:
    return {
        "clientPlatform": "copilotcom-web",
        "clientAppName": "Office",
        "clientEntrypoint": "copilotcom-officeweb",
        "clientSessionId": session_id,
        "ProductCategory": "Chat",
        "clientAppType": "Web",
        "productEntryPoint": "ChatPanel",
        "deviceOS": "Windows",
        "deviceType": "Desktop",
        "clientPlatformVersion": "10",
    }


def _location_info() -> dict:
    now = datetime.now().astimezone()
    offset = now.utcoffset()
    return {
        "timeZoneOffset": offset.total_seconds() / 3600 if offset else 0,
        "timeZone": now.tzname() or "UTC",
    }


def chat_frame(text: str, request_id: str, session_id: str, start_of_session: bool) -> dict:
    """网页客户端为一条用户消息发出的 ``chat`` 调用帧。"""
    client_info = _client_info(session_id)
    return {
        "arguments": [{
            "source": "officeweb",
            "clientCorrelationId": request_id,
            "sessionId": session_id,
            "optionsSets": OPTIONS_SETS,
            "streamingMode": "ConciseWithPadding",
            "options": {},
            "extraExtensionParameters": {},
            "allowedMessageTypes": ALLOWED_MESSAGE_TYPES,
            "sliceIds": [],
            "threadLevelGptId": {},
            "requestId": request_id,
            "traceId": request_id,
            "isStartOfSession": start_of_session,
            "clientInfo": client_info,
            "message": {
                "author": "user",
                "inputMethod": "Keyboard",
                "text": text,
                "entityAnnotationTypes": ["People", "File", "Event", "Email", "TeamsMessage"],
                "requestId": request_id,
                "locationInfo": _location_info(),
                "locale": "en-us",
                "messageType": "Chat",
                "experienceType": "Default",
                "adaptiveCards": [],
                "clientPreferences": {"executionControls": {"web": {}, "work": {}}},
                "connectedFederatedConnections": ["dummyId"],
                "clientInfo": client_info,
            },
            "plugins": [{"Id": "BingWebSearch", "Source": "BuiltIn"}],
            "isSbsSupported": True,
            "tone": "Magic",
            "renderReferencesBehindEOS": True,
            "disconnectBehavior": "continue",
        }],
        "invocationId": "0",
        "target": "chat",
        "type": 4,
    }


def encode(record: dict) -> bytes:
    """序列化一条 SignalR 记录（JSON + 记录分隔符）。"""
    return (json.dumps(record, ensure_ascii=False) + RECORD_SEPARATOR).encode("utf-8")


HANDSHAKE = encode({"protocol": "json", "version": 1})
PING = encode({"type": 6})


def split_records(payload: str | bytes) -> list[dict]:
    """把一帧 socket 数据拆成 SignalR 记录（非 JSON 片段跳过）。"""
    if isinstance(payload, (bytes, bytearray)):
        payload = payload.decode("utf-8", "replace")
    records = []
    for part in payload.split(RECORD_SEPARATOR):
        part = part.strip()
        if not part:
            continue
        try:
            obj = json.loads(part)
        except ValueError:
            continue
        if isinstance(obj, dict):
            records.append(obj)
    return records


def _is_reply(message: dict) -> bool:
    """是机器人的正文回答（而不是"稍等…"进度、建议、搜索查询等侧信道）。"""
    return (
        message.get("author") == "bot"
        and message.get("messageType") in (None, "Chat")
        and isinstance(message.get("text"), str)
        and message.get("contentOrigin") != "EarlyProgress"
        and message.get("contentType") != "EarlyProgress"
    )


class TurnParser:
    """把一回合的记录流转成增量回答文本。

    回答先到的是带开头文本的 update，随后是 writeAtCursor 增量，最后是全文快照
    （isLastUpdate 与 type:2 item）。快照只补增量漏掉的部分，不会重复输出。
    done / error / conversation_id 随对应记录到达填好。
    """

    def __init__(self) -> None:
        self.text = ""
        self.conversation_id: str | None = None
        self.done = False
        self.error: str | None = None
        self.started_at = time.time()

    def feed(self, record: dict) -> list[str]:
        kind = record.get("type")
        if kind == 1 and record.get("target") == "update":
            chunks: list[str] = []
            for arg in record.get("arguments") or []:
                if isinstance(arg, dict):
                    chunks.extend(self._update(arg))
            return chunks
        if kind == 2:   # chat 调用的最终结果
            item = record.get("item") or {}
            self._note_conversation(item)
            result = item.get("result") or {}
            if result.get("value") not in (None, "Success"):
                self.error = result.get("message") or result.get("value")
            replies = [m["text"] for m in item.get("messages") or []
                       if isinstance(m, dict) and _is_reply(m)]
            return self._sync(replies[-1]) if replies else []
        if kind == 3:   # 调用完成
            if record.get("error"):
                self.error = record["error"]
            self.done = True
        elif kind == 7:  # 服务端关闭 hub
            self.error = record.get("error") or "Copilot 关闭了聊天 socket"
            self.done = True
        return []

    def _update(self, arg: dict) -> list[str]:
        self._note_conversation(arg)
        chunks: list[str] = []
        delta = arg.get("writeAtCursor")
        if isinstance(delta, str) and delta:
            self.text += delta
            chunks.append(delta)
        for message in arg.get("messages") or []:
            if isinstance(message, dict) and _is_reply(message):
                chunks.extend(self._sync(message["text"]))
        return chunks

    def _sync(self, full: str) -> list[str]:
        """快照只产出增量没覆盖到的尾巴（前文重写则保持已输出内容）。"""
        if not full.startswith(self.text):
            return []
        new = full[len(self.text):]
        self.text = full
        return [new] if new else []

    def _note_conversation(self, obj: dict) -> None:
        if not self.conversation_id and obj.get("conversationId"):
            self.conversation_id = obj["conversationId"]
