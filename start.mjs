import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.dirname(fileURLToPath(import.meta.url));
const backendDir = path.join(root, "aquatrack-backend");
const frontendDir = path.join(root, "aquatrack-frontend");

const venvPython = process.platform === "win32"
  ? path.join(backendDir, ".venv", "Scripts", "python.exe")
  : path.join(backendDir, ".venv", "bin", "python");
const python = existsSync(venvPython) ? venvPython : "python";
const npmCmd = process.platform === "win32" ? "npm.cmd" : "npm";

function pipePrefixed(stream, label, out) {
  let buf = "";
  stream.on("data", (chunk) => {
    buf += chunk.toString();
    const lines = buf.split(/\r?\n/);
    buf = lines.pop() ?? "";
    for (const line of lines) out.write(`[${label}] ${line}\n`);
  });
  stream.on("end", () => { if (buf) out.write(`[${label}] ${buf}\n`); });
}

const children = [];
function launch(label, cmd, args, cwd) {
  const proc = spawn(cmd, args, {
    cwd,
    stdio: ["ignore", "pipe", "pipe"],
    shell: process.platform === "win32" && cmd.endsWith(".cmd"),
  });
  pipePrefixed(proc.stdout, label, process.stdout);
  pipePrefixed(proc.stderr, label, process.stderr);
  children.push(proc);
  return proc;
}

// ponytail: built-in Windows .NET SerialPort fallback so USB-connected ESP32 streams live readings even when Wi-Fi hotspot fails
const usbBridgeScript = `
$configPath = Join-Path (Get-Location) 'esp32\\sketch_nov23a\\aquatrack_config.h'
if (-not (Test-Path $configPath)) { throw "ESP32 config not found: $configPath" }
$config = Get-Content -Path $configPath -Raw
$keyMatch = [regex]::Match($config, 'const\\s+char\\*\\s+DEVICE_KEY\\s*=\\s*"([^"]+)"')
if (-not $keyMatch.Success -or $keyMatch.Groups[1].Value -eq 'paste-the-api-key-generated-for-this-device') {
  throw "Set a registered DEVICE_KEY in esp32\\sketch_nov23a\\aquatrack_config.h before starting the USB bridge."
}
$key = $keyMatch.Groups[1].Value
$base = 'http://127.0.0.1:8000/api/ingest'
$headers = @{ 'X-Device-Key' = $key; 'Content-Type' = 'application/json' }
$warnedBusy = $false
Start-Sleep -Seconds 3

while ($true) {
  $ports = [System.IO.Ports.SerialPort]::GetPortNames()
  $portName = if ($ports -contains 'COM3') { 'COM3' } elseif ($ports.Count -gt 0) { $ports[0] } else { $null }
  if (-not $portName) { Start-Sleep -Seconds 3; continue }

  $sp = New-Object System.IO.Ports.SerialPort $portName, 115200, 'None', 8, 'one'
  $sp.ReadTimeout = 1500
  $sp.DtrEnable = $false
  $sp.RtsEnable = $false
  try {
    $sp.Open()
    $warnedBusy = $false
    Write-Output "Listening on $portName for ESP32 readings (USB Serial bridge active)"

    $sumFlow = 0.0; $count = 0; $lastVol = 0.0; $wifiOk = $false
    $pressureLevel = $null; $pressurePinVoltage = $null; $pressureSensorVoltage = $null
    $lastDiagnosticPulseCount = $null
    while ($sp.IsOpen) {
      try {
        $line = $sp.ReadLine().Trim()
      } catch [System.TimeoutException] { continue }
      if (-not $line) { continue }
      Write-Output $line
      if ($line -match 'HTTP 201') { $wifiOk = $true }
      if ($line -match '^\\[WiFi\\] Disconnected!') { $wifiOk = $false }
      if ($line -match '^\\[Pressure\\] Pin:\\s*([0-9.]+)\\s*V\\s+\\|\\s+Sensor:\\s*([0-9.]+)\\s*V') {
        $pressurePinVoltage = [double]$Matches[1]
        $pressureSensorVoltage = [double]$Matches[2]
        if ($line -match '\\|\\s*[0-9.]+\\s*MPa\\s*\\|\\s*([0-9.]+)\\s*PSI') {
          $pressureLevel = [double]$Matches[1]
        } else {
          $pressureLevel = $null
        }
      }
      if ($line -match 'Flow rate:\\s*([0-9.]+)\\s*L/min\\s*\\|\\s*Total:\\s*([0-9.]+)\\s*L') {
        $sumFlow += [double]$Matches[1]
        $lastVol = [double]$Matches[2]
        $count++
      }
      if ($line -match '^\\[Diagnostics\\]\\s+Flow pulses:\\s*(\\d+)\\s+\\|\\s+Wi-Fi RSSI:\\s*(-?\\d+)\\s*dBm\\s+\\|\\s+Uptime:\\s*(\\d+)\\s*s') {
        $reportedPulseCount = [long]$Matches[1]
        $wifiRssi = [int]$Matches[2]
        $uptimeSeconds = [long]$Matches[3]
        if ($null -eq $lastDiagnosticPulseCount -or $reportedPulseCount -lt $lastDiagnosticPulseCount) {
          $samplePulseCount = $reportedPulseCount
        } else {
          $samplePulseCount = $reportedPulseCount - $lastDiagnosticPulseCount
        }
        $lastDiagnosticPulseCount = $reportedPulseCount

        if (-not $wifiOk -and $count -gt 0) {
          $avg = [math]::Round($sumFlow / $count, 3)
          $body = (@{
            flow_rate = $avg
            water_volume = $lastVol
            pressure_level = $pressureLevel
            pressure_pin_voltage_v = $pressurePinVoltage
            pressure_sensor_voltage_v = $pressureSensorVoltage
            flow_pulse_count = $samplePulseCount
            wifi_rssi_dbm = $wifiRssi
            uptime_seconds = $uptimeSeconds
            sampling_interval = $count
            edge_flag = $false
          } | ConvertTo-Json -Compress)
          try {
            Invoke-RestMethod -Uri "$base/readings/" -Method Post -Headers $headers -Body $body -TimeoutSec 3 | Out-Null
            Write-Output "Forwarded to AquaTrack -> flow=$avg L/min, pulses=$samplePulseCount, total=$lastVol L"
          } catch {
            Write-Output "USB serial reading upload failed: $($_.Exception.Message)"
          }
        }
        $sumFlow = 0.0; $count = 0
        $pressureLevel = $null; $pressurePinVoltage = $null; $pressureSensorVoltage = $null
      }
    }
  } catch {
    if ($_.Exception.Message -match 'Access to the port' -and -not $warnedBusy) {
      Write-Output "$portName is currently open in Arduino IDE Serial Monitor. Close Serial Monitor in Arduino IDE to let AquaTrack stream live readings over USB."
      $warnedBusy = $true
    }
    if ($sp.IsOpen) { try { $sp.Close() } catch {} }
    Start-Sleep -Seconds 2
  }
}
`;

let stopping = false;
function shutdown(code = 0) {
  if (stopping) return;
  stopping = true;
  for (const child of children) {
    if (!child.pid || child.killed) continue;
    if (process.platform === "win32") {
      // ponytail: taskkill /T terminates the npm.cmd + vite process tree on Windows
      spawn("taskkill", ["/pid", String(child.pid), "/t", "/f"], { stdio: "ignore" });
    } else {
      child.kill("SIGTERM");
    }
  }
  setTimeout(() => process.exit(code), 300);
}

process.on("SIGINT", () => shutdown(0));
process.on("SIGTERM", () => shutdown(0));

const lanIps = Object.values(os.networkInterfaces()).flat()
  .filter((n) => n && n.family === "IPv4" && !n.internal && !n.address.startsWith("169.254."))
  .map((n) => n.address);
console.log("Starting AquaTrack backend (0.0.0.0:8000) and frontend (http://localhost:5173)...");
console.log("LOCAL-ONLY: do not expose port 8000 via public tunnels or router port forwarding.");
if (lanIps.length) console.log(`ESP32 SERVER_URL candidates: ${lanIps.map((ip) => `http://${ip}:8000`).join(", ")}`);
const backend = launch("backend", python, ["manage.py", "runserver", "0.0.0.0:8000"], backendDir);
const frontend = launch("frontend", npmCmd, ["run", "dev"], frontendDir);
if (process.platform === "win32") {
  launch("esp32-usb", "powershell.exe", ["-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", usbBridgeScript], root);
}

backend.on("exit", (code) => {
  if (!stopping) {
    console.error(`[backend] exited with code ${code ?? 1}`);
    shutdown(code ?? 1);
  }
});
frontend.on("exit", (code) => {
  if (!stopping) {
    console.error(`[frontend] exited with code ${code ?? 1}`);
    shutdown(code ?? 1);
  }
});
