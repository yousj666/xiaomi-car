#!/usr/bin/env python3
"""小米汽车控制包装器 - 让 Muse 直接调用（位置 + 空调开关 + 全部只读状态）

用法:
    car.py get_location    读取车辆 GPS 位置（WGS-84 经纬度）
    car.py ac_on           打开空调
    car.py ac_off          关闭空调
    car.py status          一次取回全部只读状态（电量/续航/里程/胎压/车窗/档位/温度/门锁/后备箱/GPS），始终输出 JSON

凭据在 ~/.xiaomi-car/credentials.json，由登录扫码环节（主聊天单独处理）写入；
本包装器不负责登录，也不会向任何人索要账号密码。
环境变量 XIAOMI_CAR_CREDENTIALS 可覆盖凭据路径（供看板后端使用）。
"""
import json
import os
import sys

# 客户端模块与本文件同目录（本地 ~/workspace/xiaomi-car/，服务器 /opt/xiaomi-car/）
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from micar_client import CREDENTIALS_PATH, MicarClient, MicarError

TOOLS = ("get_location", "ac_on", "ac_off", "status")


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in TOOLS:
        print("用法: car.py <工具名>")
        print("工具: get_location, ac_on, ac_off, status")
        return

    tool = sys.argv[1]
    creds_path = os.environ.get("XIAOMI_CAR_CREDENTIALS") or CREDENTIALS_PATH

    if tool == "status":
        # status 一律输出 JSON（成功为状态数据，失败为 {"logged_in": false, "error": ...}），
        # 供网页看板后端直接解析；失败时不抛 traceback。
        try:
            result = MicarClient(creds_path).get_status()
        except MicarError as err:
            print(json.dumps({"logged_in": False, "error": str(err)}, ensure_ascii=False))
            return
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    try:
        client = MicarClient(creds_path)
        if tool == "get_location":
            result = client.get_location()
        elif tool == "ac_on":
            result = client.set_ac(True)
        else:  # ac_off
            result = client.set_ac(False)
    except MicarError as err:
        print(f"错误: {err}")
        return

    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
