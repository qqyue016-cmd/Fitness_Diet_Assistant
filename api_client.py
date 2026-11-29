"""Streamlit 侧 HTTP 客户端：替代对 db / service / ai 的直接调用。"""
import json
import os
from typing import Any, Iterator

import httpx

_BASE_URL = os.getenv('API_BASE_URL', 'http://127.0.0.1:8000')
_PREFIX = '/api/v1'
_DEFAULT_TIMEOUT = 10.0
_CHAT_TIMEOUT = httpx.Timeout(180.0, connect=10.0)



class ApiCallError(Exception):
    """服务端业务错误或网络错误"""

    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


_client: httpx.Client | None = None


def _get_client() -> httpx.Client:
    global _client
    if _client is None:
        _client = httpx.Client(base_url=_BASE_URL + _PREFIX,
                               timeout=_DEFAULT_TIMEOUT)
    return _client


def _parse_error(resp: httpx.Response) -> ApiCallError:
    try:
        err = resp.json()['error']
        return ApiCallError(resp.status_code, err['code'], err['message'])
    except Exception:
        # 刻意宽泛：非 JSON 响应、HTML 错误页、缺 error 键都要降级成统一错误，
        # 不能再抛 JSONDecodeError 盖住原始状态码
        return ApiCallError(resp.status_code, 'BAD_RESPONSE',
                            f'服务端返回非预期格式（HTTP {resp.status_code}）')


def _call(method: str, path: str, *, timeout: float | None = None, **kwargs) -> Any:
    try:
        resp = _get_client().request(method, path,
                                     timeout=timeout if timeout is not None else _DEFAULT_TIMEOUT,
                                     **kwargs)
    except httpx.HTTPError as e:
        raise ApiCallError(0, 'NETWORK_ERROR', f'无法连接后端服务：{e}') from e

    if not resp.is_success:
        raise _parse_error(resp)
    if resp.status_code == 204:
        return None
    return resp.json()


def get_food(name: str) -> dict:
    return _call('GET', '/foods', params={'name': name})


def get_food_names() -> list[str]:
    return _call('GET', '/foods/names')


def search_foods(keyword: str, limit: int = 10) -> list[dict]:
    return _call('GET', '/foods/search', params={'keyword': keyword, 'limit': limit})


def create_plan(payload: dict) -> dict:
    return _call('POST', '/plan', json=payload)


def add_intake(date: str, food_name: str, grams: float) -> dict:
    return _call('POST', '/intake',
                 json={'date': date, 'food_name': food_name, 'grams': grams})


def list_intake(date: str | None = None) -> list[dict]:
    params = {'date': date} if date else None
    return _call('GET', '/intake', params=params)


def delete_intake(intake_id: int) -> None:
    _call('DELETE', f'/intake/{intake_id}')


def daily_summary(date: str, target: dict) -> dict:
    return _call('POST', '/summary', json={'date': date, 'target': target})


def parse_meal(text: str) -> dict:
    return _call('POST', '/parse', json={'text': text}, timeout=60.0)


def stream_chat(messages: list[dict], target: dict, goal: str = '') -> Iterator[dict]:
    """逐条产出 /chat 的 SSE 事件（text / tool / tool_result）。

    服务端的 done 与 error 不产出：done 用于判定流是否完整，error 转成 ApiCallError。
    """
    payload = {
        'messages': [{'role': m['role'], 'content': m['content']} for m in messages],
        'target': target,
        'goal': goal,
    }
    got_done = False

    try:
        with _get_client().stream('POST', '/chat', json=payload,
                                  timeout=_CHAT_TIMEOUT) as resp:
            if not resp.is_success:
                resp.read()                      # stream 模式下不先 read，json() 会抛 ResponseNotRead
                raise _parse_error(resp)

            for line in resp.iter_lines():
                if not line.startswith('data: '):
                    continue
                try:
                    ev = json.loads(line[len('data: '):])
                except ValueError:
                    continue                     # 坏帧跳过，不中断整条流

                kind = ev.get('type')
                if kind == 'done':
                    got_done = True
                    break
                if kind == 'error':
                    raise ApiCallError(resp.status_code,
                                       ev.get('code', 'AI_UPSTREAM_ERROR'),
                                       ev.get('message', 'AI 服务出错'))
                yield ev
    except httpx.ConnectError as e:
        raise ApiCallError(0, 'NETWORK_ERROR', f'无法连接后端服务：{e}') from e
    except httpx.HTTPError as e:
        raise ApiCallError(0, 'NETWORK_ERROR', f'响应中断：{e}') from e

    if not got_done:
        raise ApiCallError(0, 'STREAM_INTERRUPTED', 'AI 响应中断，请重试')

