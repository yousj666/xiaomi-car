<?php
/**
 * 小米 YU7 看板后端（按需查询，不轮询）。
 *  - GET  api.php            → 返回全部只读状态 JSON（car.py status）
 *  - POST api.php?action=ac&on=1|0 → 空调开关（唯一控制）
 * 凭据在 /opt/xiaomi-car/credentials.json（登录后由主聊天同步写入，600，属主 www）。
 * 未登录时返回 {"logged_in": false, ...}，看板显示未登录态，不编造任何数值。
 */
header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: no-store');

$py = '/opt/xiaomi-car/car.py';
$creds = '/opt/xiaomi-car/credentials.json';

function run_car($args) {
    global $py, $creds;
    // 凭据路径用命令行环境变量传入（不用 putenv，宝塔 FPM 禁了它）
    $cmd = 'XIAOMI_CAR_CREDENTIALS=' . escapeshellarg($creds)
         . ' python3 ' . escapeshellarg($py) . ' ' . $args . ' 2>&1';
    $out = shell_exec($cmd);
    if ($out === null || $out === false) {
        return null;
    }
    return $out;
}

$action = $_GET['action'] ?? 'status';

if ($action === 'ac') {
    $on = (($_POST['on'] ?? $_GET['on'] ?? '') === '1') ? 'ac_on' : 'ac_off';
    $out = run_car($on);
    if ($out === null) {
        echo json_encode(['ok' => false, 'error' => '后端无法执行 car.py'], JSON_UNESCAPED_UNICODE);
        exit;
    }
    $data = json_decode($out, true);
    if ($data === null) {
        // car.py 失败时输出 "错误: ..." 纯文本
        echo json_encode(['ok' => false, 'error' => trim($out)], JSON_UNESCAPED_UNICODE);
        exit;
    }
    echo json_encode(['ok' => true, 'result' => $data], JSON_UNESCAPED_UNICODE);
    exit;
}

// 默认：status
$out = run_car('status');
if ($out === null) {
    echo json_encode(['logged_in' => false, 'error' => '后端无法执行 car.py'], JSON_UNESCAPED_UNICODE);
    exit;
}
$data = json_decode($out, true);
if ($data === null) {
    echo json_encode(['logged_in' => false, 'error' => '后端解析失败：' . trim($out)], JSON_UNESCAPED_UNICODE);
    exit;
}
echo json_encode($data, JSON_UNESCAPED_UNICODE);
