"""馆台到两台练习台的 HTTP 客户端。

两台各用自己的库和本地顺序；馆台只通过请求了解实况，不与任何台端共用
事务或台钟。台端不可达或回件失答时，相关事实保持未核实。
"""
import json
import os
from contextlib import closing
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


class StationUnavailable(RuntimeError):
    pass


class StationRejected(RuntimeError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


class StationClient:
    def __init__(self, base, timeout=5):
        self.base = base.rstrip('/')
        self.timeout = timeout

    def _request(self, path, fields=None):
        if fields is None:
            request = Request(self.base + path)
        else:
            request = Request(self.base + path, urlencode(fields).encode('ascii'),
                              {'Content-Type': 'application/x-www-form-urlencoded'})
        try:
            with closing(urlopen(request, timeout=self.timeout)) as response:
                return response.status, response.read().decode('utf-8')
        except HTTPError as error:
            raise StationRejected(error.code, error.read().decode('utf-8', errors='replace')) from None
        except (URLError, TimeoutError, OSError) as error:
            raise StationUnavailable(str(error)) from None

    def state(self):
        try:
            _, body = self._request('/state')
        except StationUnavailable:
            return None
        try:
            return json.loads(body)
        except json.JSONDecodeError:
            return None

    def record(self, operation, action, subject):
        try:
            _, body = self._request('/record', {'operation': operation, 'action': action,
                                                'subject': subject})
        except StationRejected as rejected:
            if rejected.status == 409:
                raise
            raise StationUnavailable(rejected.message) from None
        return body


class StationGateway:
    """按台端角色封装现场办理页需要的业务动作。

    地址在每次请求时从环境变量解析，使 `start` 入口在模块导入后才设置的
    练习台地址也能生效；测试可显式注入固定客户端。
    """

    def __init__(self, clamp_client=None, walk_client=None):
        self._clamp = clamp_client
        self._walk = walk_client

    def _resolve(self, role, injected):
        if injected is not None:
            return injected
        env_name = f'HOLD_{role.upper()}_URL'
        base = os.environ.get(env_name)
        if not base:
            return None
        return StationClient(base)

    def client(self, role):
        injected = self._clamp if role == 'clamp' else self._walk
        return self._resolve(role, injected)

    def snapshot(self, role):
        client = self.client(role)
        return None if client is None else client.state()

    def record(self, role, operation, action, subject):
        client = self.client(role)
        if client is None:
            raise StationUnavailable(f'{role} 台端地址未配置')
        return client.record(operation, action, subject)
