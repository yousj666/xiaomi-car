# Xiaomi Car — 小米汽车状态查询 + 空调开关

非官方接口的精简客户端：读取车辆 GPS 位置、一次取回全部只读状态、开关空调。
只做这两个方向：**只读状态 + 空调开关**，不做锁车、车窗、设温、启动等其他控制。

> 注意：这是非官方接口，随时可能因小米改接口而失效。仅供个人自用学习，
> 请勿用于他人车辆。凭据请勿提交到仓库。

## 文件

| 文件 | 作用 |
| --- | --- |
| `car.py` | CLI：`get_location` / `ac_on` / `ac_off` / `status` |
| `micar_client.py` | 客户端：凭据加载、passToken 续期、接口调用（纯标准库，零第三方依赖） |
| `credentials.example.json` | 凭据结构示例；真实凭据放 `~/.xiaomi-car/credentials.json`（600 权限），切勿提交 |
| `dashboard/index.html` | 看板前端（移动端优先，手动刷新，不轮询） |
| `dashboard/api.php` | 看板后端示例：按需调 `car.py status` / `ac_on` / `ac_off` |

## 用法

```bash
python3 car.py get_location   # 读取车辆 GPS 位置（WGS-84）
python3 car.py status         # 一次取回全部只读状态，输出 JSON
python3 car.py ac_on          # 打开空调
python3 car.py ac_off         # 关闭空调
```

凭据路径可用环境变量覆盖：`XIAOMI_CAR_CREDENTIALS=/path/to/credentials.json`

## 登录

本仓库不实现登录、不索要账号密码。登录需另外走小米账号扫码流程
（`account.xiaomi.com/longPolling/loginUrl`，SID=`iccc_app_api`，
回调 `https://mobile.iccc.xiaomiev.com/mobile/sts`），拿到 passToken 后写入
`~/.xiaomi-car/credentials.json`，本客户端只负责用 passToken 续期 serviceToken。

建议用共享账号模式：车主在小米汽车 App 里把车授权共享给一个新小米账号，
deviceId 可自动生成，不要用主账号直连。

## 接口事实

- 参考实现：[chhc007/micar_homeassistant](https://github.com/chhc007/micar_homeassistant)（MIT）
- 服务端：`https://mobile.iccc.xiaomiev.com`，SID=`iccc_app_api`
- 状态查询：POST `/mobile/clientbusiness/IcccCarControlService/subscriptions`
- 属性控制：POST `/mobile/clientbusiness/IcccCarControlService/properties`，
  空调开关 iid `7.1.1`（1=开 / 0=关），本客户端唯一暴露的控制

`car.py status` 一次取回 26 个只读属性：电量、续航、里程、档位、门锁、
后备箱、车内温度、目标温度、四轮胎压、四车窗、除霜、极速制冷/制热、
远程启动状态/时间、GPS。缺失属性返回 null，绝不编造数值。

## 看板

`dashboard/` 是一套可选的看板：打开页面查一次，之后只响应手动「刷新数据」，
不轮询、不设后台任务。未登录时显示未登录态，全部数值为 —。
控制只限空调开关，点按前弹确认。

安全提醒：看板本身不带访问控制，部署到公网前请自行加门禁
（例如配对码、Basic Auth、内网访问），否则知道链接的人能看到车辆实时位置、
也能开关空调。原作者的线上看板已因此下线，本仓库只开源代码。

## License

MIT
