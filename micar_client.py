#!/usr/bin/env python3
"""小米汽车云端 API 客户端（精简版：GPS 位置 + 空调开关 + 全部只读状态查询）。

接口事实来源（2026-11-21 调研核实，见 README.md）：
- 参考实现：chhc007/micar_homeassistant（MIT，custom_components/micar_base/api.py
  的 MicarAPI 类，纯标准库实现）——本文件按其公开的接口规格独立编写，未复制代码。
- 服务端：https://mobile.iccc.xiaomiev.com ，SID = iccc_app_api（小米汽车 App 同源）。
- 状态查询：POST /mobile/clientbusiness/IcccCarControlService/subscriptions
    GPS 经度 iid 13.1.9、纬度 13.1.10、坐标类型 13.1.8（==2 时为 GCJ-02，需转 WGS-84）
    全部只读属性 iid 见 STATUS_IIDS（与参考实现 const.py 的 FREE_IIDS 一致，共 26 个）
- 属性控制：POST /mobile/clientbusiness/IcccCarControlService/properties
    空调开关 iid 7.1.1（1=开，0=关）——本客户端唯一暴露的控制

凭据：~/.xiaomi-car/credentials.json（权限应为 600），字段见 credentials.example.json。
登录（扫码）不在本文件实现：由主聊天单独走 guopenglong 扫码流程
（account.xiaomi.com/longPolling/loginUrl，SID=iccc_app_api，
回调 https://mobile.iccc.xiaomiev.com/mobile/sts）拿到 passToken 后写入凭据文件，
本客户端只负责用 passToken 续期 serviceToken 并调用上述接口。
控制只暴露空调开关；其余属性一律只读查询，不写任何控制。
"""
from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import urllib.error
import urllib.request
import uuid
from datetime import datetime
from urllib.parse import quote

BASE_URL = "https://mobile.iccc.xiaomiev.com"
PASSPORT_URL = "https://account.xiaomi.com"
SID = "iccc_app_api"

EP_SUBSCRIPTIONS = "/mobile/clientbusiness/IcccCarControlService/subscriptions"
EP_PROPERTIES = "/mobile/clientbusiness/IcccCarControlService/properties"
EP_USER_CAR_LIST = "/mobile/clientbusiness/IcccUserAuthService/getUserCarListV3"

IID_AC_SWITCH = "7.1.1"        # 空调开关：1 开 / 0 关（唯一控制）
IID_COORD_TYPE = "13.1.8"      # 坐标类型：2 = GCJ-02
IID_LONGITUDE = "13.1.9"       # 经度
IID_LATITUDE = "13.1.10"       # 纬度
GPS_IIDS = [IID_COORD_TYPE, IID_LONGITUDE, IID_LATITUDE]

# ---- 只读属性 IIDs（与参考实现 const.py FREE_IIDS 一致） ----
IID_BATTERY = "4.4.1"          # 电量 %
IID_RANGE = "4.4.3"            # 剩余续航 km
IID_MILEAGE = "13.2.1"         # 累计里程 km
IID_GEAR = "13.6.1"            # 档位：0=P 1=R 2=N 3=D
IID_DOOR_LOCK = "2.1.3"        # 门锁：1=解锁 2=锁定
IID_TRUNK = "2.8.3"            # 电动后备箱：0=关 6=开启（1/2/3/4/5 为过渡态）
IID_CABIN_TEMP = "7.2.1"       # 车内温度 ℃
IID_TARGET_TEMP = "7.2.3"      # 目标温度 ℃（只读显示，不暴露设温控制）
IID_DEFROST = "7.1.4"          # 空调除霜状态
IID_AC_MAX_COOL = "7.7.13"     # 空调极速制冷状态
IID_AC_MAX_HEAT = "7.7.12"     # 空调极速制热状态
IID_TP_FL = "9.1.1"            # 主驾胎压
IID_TP_FR = "9.2.1"            # 副驾胎压
IID_TP_RL = "9.3.1"            # 左后胎压
IID_TP_RR = "9.4.1"            # 右后胎压
IID_TP_UNIT = "9.5.1"          # 胎压单位：0=KPA 1=BAR 2=PSI
IID_WIN_FL = "5.1.1"           # 主驾车窗位置 %
IID_WIN_FR = "5.2.1"           # 副驾车窗位置 %
IID_WIN_RL = "5.3.1"           # 左后车窗位置 %
IID_WIN_RR = "5.4.1"           # 右后车窗位置 %
IID_REMOTE_START = "13.11.4"   # 远程启动状态：0=未启动 1=已启动（只读）
IID_LAST_START = "13.11.5"     # 最近启动时间（毫秒时间戳，只读）

# 一次订阅取回的全部只读属性（26 个，与 FREE_IIDS 相同）
STATUS_IIDS = [
    "7.1.1", "7.1.4", "7.2.3", "7.2.1", "7.7.13", "7.7.12",
    "4.4.1", "4.4.3",
    "2.1.3", "2.8.3",
    "9.1.1", "9.2.1", "9.3.1", "9.4.1",
    "5.1.1", "5.2.1", "5.3.1", "5.4.1",
    "13.1.8", "13.1.9", "13.1.10",
    "13.2.1", "13.6.1",
    "13.11.4", "13.11.5",
    "9.5.1",
]

GEAR_MAP = {0: "P", 1: "R", 2: "N", 3: "D"}
DOOR_LOCK_MAP = {1: "解锁", 2: "锁定"}
TRUNK_MAP = {0: "关", 1: "开启中", 2: "正在关闭", 3: "关闭停止",
             4: "开启停止", 5: "正在开启", 6: "开启"}
REMOTE_START_MAP = {0: "未启动", 1: "已启动"}

CREDENTIALS_PATH = os.path.expanduser("~/.xiaomi-car/credentials.json")

# 与小米汽车 App 一致的设备指纹字段（请求体要求 camelCase 设备信息）
DEVICE_INFO = {
    "deviceAppVersion": "2.7.0",
    "deviceModel": "2509FPN0BC",
    "deviceOsType": "android",
    "deviceOsVersion": "BP2A.250605.031.A3",
    "deviceVendor": "Xiaomi",
}
UA = ("Mozilla/5.0 (Linux; Android 16; 2509FPN0BC) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36")


class MicarError(Exception):
    """客户端错误（未登录、令牌失效、服务端报错等）。"""


# ---------- GCJ-02 → WGS-84（公开标准算法） ----------

def _out_of_china(lat: float, lng: float) -> bool:
    return not (72.004 <= lng <= 137.8347 and 0.8293 <= lat <= 55.8271)


def _transform_lat(x: float, y: float) -> float:
    ret = (-100.0 + 2.0 * x + 3.0 * y + 0.2 * y * y + 0.1 * x * y
           + 0.2 * math.sqrt(abs(x)))
    ret += (20.0 * math.sin(6.0 * x * math.pi)
            + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
    ret += (20.0 * math.sin(y * math.pi)
            + 40.0 * math.sin(y / 3.0 * math.pi)) * 2.0 / 3.0
    ret += (160.0 * math.sin(y / 12.0 * math.pi)
            + 320.0 * math.sin(y * math.pi / 30.0)) * 2.0 / 3.0
    return ret


def _transform_lng(x: float, y: float) -> float:
    ret = (300.0 + x + 2.0 * y + 0.1 * x * x + 0.1 * x * y
           + 0.1 * math.sqrt(abs(x)))
    ret += (20.0 * math.sin(6.0 * x * math.pi)
            + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
    ret += (20.0 * math.sin(x * math.pi)
            + 40.0 * math.sin(x / 3.0 * math.pi)) * 2.0 / 3.0
    ret += (150.0 * math.sin(x / 12.0 * math.pi)
            + 300.0 * math.sin(x / 30.0 * math.pi)) * 2.0 / 3.0
    return ret


def gcj02_to_wgs84(lat: float, lng: float) -> tuple[float, float]:
    if _out_of_china(lat, lng):
        return lat, lng
    a = 6378245.0
    ee = 0.00669342162296594323
    dlat = _transform_lat(lng - 105.0, lat - 35.0)
    dlng = _transform_lng(lng - 105.0, lat - 35.0)
    radlat = lat / 180.0 * math.pi
    magic = 1 - ee * math.sin(radlat) ** 2
    sqrtmagic = math.sqrt(magic)
    dlat = (dlat * 180.0) / ((a * (1 - ee)) / (magic * sqrtmagic) * math.pi)
    dlng = (dlng * 180.0) / (a / sqrtmagic * math.cos(radlat) * math.pi)
    return lat - dlat, lng - dlng


# ---------- 客户端 ----------

class MicarClient:
    """凭据驱动的精简客户端：构造时只读本地凭据文件，不联网、不登录。"""

    def __init__(self, credentials_path: str = CREDENTIALS_PATH):
        self.credentials_path = credentials_path
        creds = self._load_credentials()
        self.pass_token = creds.get("passToken", "")
        self.user_id = creds.get("userId", "")
        self.c_user_id = creds.get("cUserId", "")
        self.device_id = creds.get("deviceId", "")
        # mobileId 必须与 deviceId 一致（令牌绑定该设备）
        self.mobile_id = creds.get("mobileId", "") or self.device_id
        self.vid = creds.get("vid", "")
        self._service_token = creds.get("serviceToken", "")
        self._ph = creds.get("iccc_app_api_ph", "")
        self._slh = creds.get("iccc_app_api_slh", "")

    def _load_credentials(self) -> dict:
        if not os.path.exists(self.credentials_path):
            raise MicarError(
                f"未登录：凭据文件不存在（{self.credentials_path}）。"
                "登录扫码环节由主聊天单独处理，完成后会写入该文件。")
        with open(self.credentials_path, encoding="utf-8") as f:
            return json.load(f)

    # ----- 令牌续期：passToken → serviceToken（280 字符） -----
    def refresh_token(self) -> None:
        if not self.pass_token:
            raise MicarError("凭据缺少 passToken，需重新走登录流程。")
        if not self.device_id:
            raise MicarError("凭据缺少 deviceId（令牌绑定设备），需重新走登录流程。")
        cookie = (f"passToken={self.pass_token};userId={self.user_id};"
                  f"deviceId={self.device_id}")
        url = (f"{PASSPORT_URL}/pass/serviceLogin?_json=true"
               f"&appName=com.mi.car.mobile&sid={SID}&_locale=zh_CN")
        body = self._http_get(url, headers={"Cookie": cookie})
        resp = self._parse_prefixed_json(body)
        if resp.get("code") != 0:
            raise MicarError(f"passToken 续期失败: {resp.get('description')}")
        nonce, ssec, loc = resp.get("nonce"), resp.get("ssecurity"), resp.get("location")
        if not (nonce and ssec and loc):
            raise MicarError("续期响应缺字段（nonce/ssecurity/location）")
        client_sign = base64.b64encode(
            hashlib.sha1(f"nonce={nonce}&{ssec}".encode()).digest()).decode()
        _, headers = self._http_get_raw(loc + "&clientSign=" + quote(client_sign))
        cookies = self._cookies_from(headers)
        token = cookies.get("serviceToken", "")
        if not token:
            raise MicarError("续期完成但未拿到 serviceToken")
        self._service_token = token
        self.c_user_id = cookies.get("cUserId", self.c_user_id)
        self._ph = cookies.get(f"{SID}_ph", "")
        self._slh = cookies.get(f"{SID}_slh", "")

    def _ensure_token(self) -> None:
        if not self._service_token:
            self.refresh_token()

    # ----- HTTP 基础 -----
    @staticmethod
    def _parse_prefixed_json(body: str) -> dict:
        text = body.strip()
        prefix = "&&&START&&&"
        if text.startswith(prefix):
            text = text[len(prefix):]
        return json.loads(text)

    @staticmethod
    def _cookies_from(headers) -> dict:
        out = {}
        raw = headers.get("Set-Cookie", "") if headers else ""
        for part in raw.split(","):
            kv = part.split(";")[0].strip()
            if "=" in kv:
                k, v = kv.split("=", 1)
                out[k.strip()] = v.strip()
        return out

    def _http_get(self, url: str, headers: dict | None = None) -> str:
        body, _ = self._http_get_raw(url, headers=headers)
        return body

    @staticmethod
    def _http_get_raw(url: str, headers: dict | None = None):
        h = {"User-Agent": UA}
        if headers:
            h.update(headers)
        req = urllib.request.Request(url, headers=h, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.read().decode(errors="replace"), resp.headers
        except urllib.error.HTTPError as e:
            return e.read().decode(errors="replace"), e.headers

    def _api_post(self, path: str, body: dict) -> dict:
        self._ensure_token()
        cookie = ";".join([
            f"serviceToken={self._service_token}",
            f"cUserId={self.c_user_id}",
            f"userId={self.user_id}",
            f"mobileId={self.mobile_id}",
            f"{SID}_ph={self._ph}",
            f"{SID}_slh={self._slh}",
        ])
        headers = {
            "User-Agent": UA,
            "cookie": cookie,
            "request-source": "app",
            "Content-Type": "application/json; charset=utf-8",
        }
        payload = json.dumps(body).encode()
        headers["Content-Length"] = str(len(payload))
        req = urllib.request.Request(BASE_URL + path, data=payload,
                                     headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode())
        except urllib.error.HTTPError as e:
            txt = e.read().decode(errors="replace")
            if e.code == 401:
                raise MicarError(f"令牌失效(401): {txt[:100]}") from e
            raise MicarError(f"HTTP {e.code}: {txt[:150]}") from e

    def _device_body(self) -> dict:
        return dict(DEVICE_INFO)

    # ----- 功能 1：读取 GPS 位置 -----
    def get_location(self) -> dict:
        """查询车辆 GPS，返回 WGS-84 经纬度 dict。

        数据通道：subscriptions 接口一次取回 13.1.8/13.1.9/13.1.10 三个属性；
        coordinateType == 2（GCJ-02）时转换为 WGS-84 后返回。
        """
        if not self.vid:
            raise MicarError("凭据缺少 vid（车辆 ID），需在登录后补齐。")
        body = {
            "ignoreSessionDurationLimit": False,
            "iids": GPS_IIDS,
            "mobileId": self.mobile_id,
            "subId": self.mobile_id + "carControl",
            "topics": ["naviReportRegular"],
            "vid": self.vid,
            **self._device_body(),
        }
        data = self._api_post(EP_SUBSCRIPTIONS, body)
        props = {}
        for item in (data.get("data") or {}).get("properties", []):
            if isinstance(item, dict) and item.get("iid") is not None:
                props[str(item["iid"])] = item.get("value")
        try:
            lng = float(props[IID_LONGITUDE])
            lat = float(props[IID_LATITUDE])
        except (KeyError, TypeError, ValueError):
            raise MicarError(f"服务端未返回 GPS 属性，原始属性：{props}")
        coord_type = props.get(IID_COORD_TYPE)
        if coord_type is not None and int(coord_type) == 2:
            lat, lng = gcj02_to_wgs84(lat, lng)
        return {
            "latitude": lat,
            "longitude": lng,
            "coordinate_type": coord_type,
            "crs": "WGS-84",
            "vid": self.vid,
        }

    # ----- 功能 2：开关空调 -----
    def set_ac(self, on: bool) -> dict:
        """空调开关：properties 通道写 iid 7.1.1（1=开 / 0=关）。仅开关，不设温。"""
        if not self.vid:
            raise MicarError("凭据缺少 vid（车辆 ID），需在登录后补齐。")
        value = 1 if on else 0
        body = {
            "mobileId": self.mobile_id,
            "params": [{"iid": IID_AC_SWITCH, "value": value, "vid": self.vid}],
            "requestId": str(uuid.uuid4()) + "-mobile",
            **self._device_body(),
        }
        result = self._api_post(EP_PROPERTIES, body)
        return {"ac": "on" if on else "off", "iid": IID_AC_SWITCH,
                "value": value, "raw": result}

    # ----- 功能 3：一次取回全部只读状态 -----
    def get_status(self) -> dict:
        """只读：一次订阅取回 STATUS_IIDS 全部 26 个属性，返回结构化状态。

        不做任何控制写操作。服务端没给的属性返回 null（看板显示为 —），绝不编造数值。
        """
        if not self.vid:
            raise MicarError("凭据缺少 vid（车辆 ID），需在登录后补齐。")
        body = {
            "ignoreSessionDurationLimit": False,
            "iids": STATUS_IIDS,
            "mobileId": self.mobile_id,
            "subId": self.mobile_id + "carControl",
            "topics": ["naviReportRegular"],
            "vid": self.vid,
            **self._device_body(),
        }
        data = self._api_post(EP_SUBSCRIPTIONS, body)
        props = {}
        for item in (data.get("data") or {}).get("properties", []):
            if isinstance(item, dict) and item.get("iid") is not None:
                props[str(item["iid"])] = item.get("value")

        def f(key: str):
            try:
                v = props.get(key)
                return None if v is None else float(v)
            except (TypeError, ValueError):
                return None

        def i(key: str):
            try:
                v = props.get(key)
                return None if v is None else int(float(v))
            except (TypeError, ValueError):
                return None

        # GPS：与 get_location 同一套转换逻辑
        location = None
        try:
            lng = float(props[IID_LONGITUDE])
            lat = float(props[IID_LATITUDE])
            coord_type = props.get(IID_COORD_TYPE)
            if coord_type is not None and int(coord_type) == 2:
                lat, lng = gcj02_to_wgs84(lat, lng)
            location = {"latitude": lat, "longitude": lng,
                        "coordinate_type": coord_type, "crs": "WGS-84"}
        except (KeyError, TypeError, ValueError):
            location = None

        # 胎压：按 9.5.1 单位统一换算成 bar
        tp_unit = i(IID_TP_UNIT)
        unit_name = {0: "KPA", 1: "BAR", 2: "PSI"}.get(tp_unit, "BAR")

        def tp(key: str):
            v = f(key)
            if v is None:
                return None
            if tp_unit == 0:
                return round(v / 100.0, 2)
            if tp_unit == 2:
                return round(v * 0.0689476, 2)
            return round(v, 2)

        # 最近启动时间：毫秒时间戳 → 本地时间字符串
        last_start = None
        ms = f(IID_LAST_START)
        if ms:
            try:
                last_start = datetime.fromtimestamp(ms / 1000.0).strftime("%Y-%m-%d %H:%M")
            except (ValueError, OSError, OverflowError):
                last_start = None

        gear = i(IID_GEAR)
        lock = i(IID_DOOR_LOCK)
        trunk = i(IID_TRUNK)
        remote = i(IID_REMOTE_START)
        ac = i(IID_AC_SWITCH)
        return {
            "logged_in": True,
            "vid": self.vid,
            "fetched_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "battery_percent": f(IID_BATTERY),
            "range_km": f(IID_RANGE),
            "mileage_km": f(IID_MILEAGE),
            "gear": GEAR_MAP.get(gear) if gear is not None else None,
            "door_lock": DOOR_LOCK_MAP.get(lock) if lock is not None else None,
            "trunk": TRUNK_MAP.get(trunk) if trunk is not None else None,
            "cabin_temp_c": f(IID_CABIN_TEMP),
            "target_temp_c": f(IID_TARGET_TEMP),
            "defrost": i(IID_DEFROST),
            "ac_on": bool(ac) if ac is not None else None,
            "ac_max_cool": i(IID_AC_MAX_COOL),
            "ac_max_heat": i(IID_AC_MAX_HEAT),
            "tire_pressure_bar": {
                "fl": tp(IID_TP_FL), "fr": tp(IID_TP_FR),
                "rl": tp(IID_TP_RL), "rr": tp(IID_TP_RR),
            },
            "tire_pressure_unit": unit_name,
            "windows_percent": {
                "fl": i(IID_WIN_FL), "fr": i(IID_WIN_FR),
                "rl": i(IID_WIN_RL), "rr": i(IID_WIN_RR),
            },
            "remote_start": REMOTE_START_MAP.get(remote) if remote is not None else None,
            "last_start_time": last_start,
            "location": location,
        }
