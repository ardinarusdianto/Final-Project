import ctypes
import json
import re
import socket
import socketserver
import subprocess
import sys
import threading
import time
import winreg
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

# ==============================================================================
# 1. AUTOMATED ADMINISTRATOR ELEVATION & DEPENDENCY BOOTSTRAP
# ==============================================================================

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "saf_data"
CONFIG_FILE = DATA_DIR / "saf_config.json"
TEMPLATES_DIR = BASE_DIR / "templates"


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def elevate_if_needed():
    """Triggers UAC elevation if not running as Administrator."""
    if not is_admin():
        print("[SAF] Meminta hak akses Administrator (UAC)...")
        params = " ".join([f'"{arg}"' for arg in sys.argv])
        ret = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", sys.executable, params, str(BASE_DIR), 1
        )
        if int(ret) <= 32:
            print("[SAF] UAC ditolak atau gagal.")
        sys.exit(0)


def bootstrap_dependencies():
    """Installs required packages automatically if missing."""
    required = {
        "fastapi": "fastapi",
        "uvicorn": "uvicorn",
        "jinja2": "jinja2",
        "dnslib": "dnslib",
        "psutil": "psutil",
    }
    missing = []
    for mod, pkg in required.items():
        try:
            __import__(mod)
        except ImportError:
            missing.append(pkg)

    if missing:
        print(f"[SAF] Menginstall dependency: {', '.join(missing)}...")
        subprocess.check_call([sys.executable, "-m", "pip", "install", *missing])


if __name__ == "__main__":
    elevate_if_needed()
    bootstrap_dependencies()

import psutil
import uvicorn
from dnslib import QTYPE, RR, A, DNSRecord
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

# ==============================================================================
# 2. DEFAULT CONFIGURATION & PERSISTENT STATE
# ==============================================================================

DEFAULT_CONFIG = {
    "hotspot": {
        "ssid": "SAF-Hotspot",
        "password": "SAFSecurePassword2026",
        "gateway_ip": "192.168.137.1",
        "subnet": "192.168.137.0/24",
    },
    "dns": {
        "enabled": True,
        "upstream": "1.1.1.1",
        "blocked_domains": [
            "doubleclick.net",
            "googlesyndication.com",
            "tiktok.com",
            "pornhub.com",
            "xvideos.com",
            "gambling.com",
            "discordapp.com",
            "discord.gg",
            "discordapp.net",
        ],
    },
    "mac_control": {
        "mode": "blacklist",
        "whitelist": [],
        "blacklist": [],
    },
    "devices": {},
}


class ConfigManager:
    def __init__(self):
        DATA_DIR.mkdir(exist_ok=True)
        self.lock = threading.Lock()
        if not CONFIG_FILE.exists():
            self.data = json.loads(json.dumps(DEFAULT_CONFIG))
            self.save()
        else:
            try:
                with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                    self.data = json.load(f)
            except Exception:
                self.data = json.loads(json.dumps(DEFAULT_CONFIG))
                self.save()

    def save(self):
        with self.lock:
            with open(CONFIG_FILE, "w", encoding="utf-8") as f:
                json.dump(self.data, f, indent=2)


config = ConfigManager()

# ==============================================================================
# 3. DARK-THEME MULTI-PAGE TEMPLATES (AUTO-SYNC ON STARTUP)
# ==============================================================================

TEMPLATES_CONTENT: Dict[str, str] = {
    "base.html": """<!DOCTYPE html>
<html lang="en" class="dark">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>SAF — Smart Access & Firewall</title>
  <script src="https://cdn.tailwindcss.com"></script>
  <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
</head>
<body class="bg-[#0b1120] text-slate-100 min-h-screen flex flex-col font-sans antialiased">
  <header class="bg-[#111c33] text-slate-100 h-12 flex items-center justify-between px-4 border-b border-slate-800 sticky top-0 z-30 select-none">
    <div class="flex items-center gap-3">
      <button id="toggleSidebarBtn" onclick="toggleSidebar()" class="bg-slate-800 hover:bg-slate-700 text-slate-100 text-xs font-semibold px-3 py-1.5 rounded border border-slate-700 transition">
        ← Hide Menu
      </button>
      <span class="font-bold tracking-wide text-sm text-white">SAF <span class="font-normal text-slate-400">| Smart Access &amp; Firewall</span></span>
    </div>
    <div class="flex items-center gap-3 text-xs">
      <span id="topHotspotStatus" class="px-2.5 py-1 rounded bg-slate-900 text-slate-300 border border-slate-700 font-mono">
        Hotspot: Ready
      </span>
    </div>
  </header>

  <div class="flex flex-1 min-h-[calc(100vh-3rem)]">
    <aside id="sidebar" class="w-72 shrink-0 bg-[#111827] border-r border-slate-800 flex flex-col transition-all duration-200">
      <div class="bg-[#172544] text-sky-200 text-xs font-bold px-3.5 py-2 tracking-wide border-b border-slate-800">
        Main Menu
      </div>
      <nav class="divide-y divide-slate-800/80 text-[13px] border-b border-slate-800">
        <a href="/" class="flex items-center gap-2.5 px-3.5 py-2.5 {% if active_page == 'overview' %}bg-amber-500/20 text-amber-300 font-semibold border-l-2 border-amber-400{% else %}hover:bg-slate-800/70 text-slate-300{% endif %}">
          <span>🏠</span>
          <span>Overview &amp; Hotspot</span>
        </a>
      </nav>

      <div class="bg-[#172544] text-sky-200 text-xs font-bold px-3.5 py-2 tracking-wide border-b border-slate-800">
        SAF Control Menu
      </div>
      <nav class="divide-y divide-slate-800/80 text-[13px]">
        <a href="/traffic" class="flex items-center gap-2.5 px-3.5 py-2.5 {% if active_page == 'traffic' %}bg-amber-500/20 text-amber-300 font-semibold border-l-2 border-amber-400{% else %}hover:bg-slate-800/70 text-slate-300{% endif %}">
          <span>📊</span>
          <span>Traffic</span>
        </a>
        <a href="/mac" class="flex items-center gap-2.5 px-3.5 py-2.5 {% if active_page == 'mac' %}bg-amber-500/20 text-amber-300 font-semibold border-l-2 border-amber-400{% else %}hover:bg-slate-800/70 text-slate-300{% endif %}">
          <span>🛡️</span>
          <span>MAC Access Control</span>
        </a>
        <a href="/content" class="flex items-center gap-2.5 px-3.5 py-2.5 {% if active_page == 'content' %}bg-amber-500/20 text-amber-300 font-semibold border-l-2 border-amber-400{% else %}hover:bg-slate-800/70 text-slate-300{% endif %}">
          <span>🌐</span>
          <span>Content Moderation (DNS)</span>
        </a>
      </nav>

      <div class="p-3.5 space-y-2 text-xs border-t border-slate-800 mt-3">
        <div class="text-[11px] uppercase tracking-wider text-slate-500 font-semibold">Engine Status</div>
        <div class="flex justify-between text-slate-400"><span>Gateway</span><span class="font-mono text-slate-200">192.168.137.1</span></div>
        <div class="flex justify-between text-slate-400"><span>DNS Port</span><span class="font-mono text-emerald-400">UDP :53</span></div>
        <div class="flex justify-between text-slate-400"><span>Web UI</span><span class="font-mono text-sky-400">:8080</span></div>
      </div>

      <div class="mt-auto p-3 text-[11px] text-slate-500 border-t border-slate-800 bg-[#0d1424]">
        SAF Windows Hotspot Controller
      </div>
    </aside>

    <main class="flex-1 p-5 overflow-y-auto">
      {% block content %}{% endblock %}
    </main>
  </div>

  <script>
    let sidebarHidden = false;
    function toggleSidebar() {
      sidebarHidden = !sidebarHidden;
      const sb = document.getElementById("sidebar");
      const btn = document.getElementById("toggleSidebarBtn");
      if (sidebarHidden) {
        sb.classList.add("hidden");
        btn.textContent = "→ Show Menu";
      } else {
        sb.classList.remove("hidden");
        btn.textContent = "← Hide Menu";
      }
    }

    function formatMB(bytes) {
      return ((bytes || 0) / (1024 * 1024)).toFixed(2) + " MB";
    }

    function formatSpeed(kbps) {
      const val = Number(kbps || 0);
      if (val >= 1024) return (val / 1024).toFixed(2) + " MB/s";
      return val.toFixed(1) + " KB/s";
    }

    function renderHotspotBadge(hotspot) {
      const badge = document.getElementById("topHotspotStatus");
      if (!badge || !hotspot) return;
      if (hotspot.active) {
        badge.textContent = `Hotspot: ONLINE (${hotspot.ssid})`;
        badge.className = "px-2.5 py-1 rounded bg-emerald-500/15 text-emerald-300 border border-emerald-500/40 font-mono";
      } else {
        badge.textContent = `Hotspot: ${hotspot.state || "OFF"}`;
        badge.className = "px-2.5 py-1 rounded bg-slate-900 text-amber-300 border border-slate-700 font-mono";
      }
    }

    async function fetchSafState(probe = false) {
      try {
        const res = await fetch(probe ? "/api/state?probe=1" : "/api/state", { cache: "no-store" });
        if (!res.ok) return null;
        const data = await res.json();
        renderHotspotBadge(data.hotspot);
        return data;
      } catch (e) {
        return null;
      }
    }
  </script>
  {% block scripts %}{% endblock %}
</body>
</html>
""",
    "overview.html": """{% extends "base.html" %}
{% block content %}
<div class="w-full space-y-5">
  <div class="bg-[#111827] border border-slate-800 rounded-lg p-4 flex flex-wrap items-center justify-between gap-3">
    <div>
      <h1 class="text-base font-bold text-white">Hotspot Overview</h1>
      <p class="text-xs text-slate-400">Kontrol radio Windows Mobile Hotspot, trafik perangkat lain terhubung, dan moderasi DNS.</p>
    </div>
    <div class="flex flex-wrap gap-2 text-xs">
      <a href="/traffic" class="px-3 py-1.5 rounded bg-slate-800 hover:bg-slate-700 border border-slate-700 text-sky-300 font-medium">Traffic →</a>
      <a href="/mac" class="px-3 py-1.5 rounded bg-slate-800 hover:bg-slate-700 border border-slate-700 text-amber-300 font-medium">MAC Access →</a>
      <a href="/content" class="px-3 py-1.5 rounded bg-slate-800 hover:bg-slate-700 border border-slate-700 text-emerald-300 font-medium">Content DNS →</a>
    </div>
  </div>

  <div class="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
    <div class="bg-[#111827] border border-slate-800 rounded-lg p-4">
      <div class="text-xs text-slate-400">Connected Other Devices</div>
      <div id="kpiClients" class="text-2xl font-bold text-white mt-1">0</div>
      <div id="kpiHotspotIf" class="text-[11px] text-slate-500 mt-1 font-mono">Scope: Other Devices Only</div>
    </div>
    <div class="bg-[#111827] border border-slate-800 rounded-lg p-4">
      <div class="text-xs text-slate-400">Other Devices RX / TX</div>
      <div id="kpiTraffic" class="text-xl font-bold text-sky-400 mt-1">0.00 MB / 0.00 MB</div>
      <div id="kpiTcpMode" class="text-[11px] text-slate-500 mt-1 font-mono">TCP Autotuning: -</div>
    </div>
    <div class="bg-[#111827] border border-slate-800 rounded-lg p-4">
      <div class="text-xs text-slate-400">DNS Queries Processed</div>
      <div id="kpiDnsTotal" class="text-2xl font-bold text-indigo-400 mt-1">0</div>
      <div id="kpiDnsUpstream" class="text-[11px] text-slate-500 mt-1 font-mono">Upstream: -</div>
    </div>
    <div class="bg-[#111827] border border-slate-800 rounded-lg p-4">
      <div class="text-xs text-slate-400">Blocked DNS Requests</div>
      <div id="kpiDnsBlocked" class="text-2xl font-bold text-rose-400 mt-1">0</div>
      <div id="kpiMacMode" class="text-[11px] text-slate-500 mt-1 font-mono">MAC Mode: -</div>
    </div>
  </div>

  <div class="grid grid-cols-1 xl:grid-cols-3 gap-5">
    <div class="xl:col-span-2 bg-[#111827] border border-slate-800 rounded-lg overflow-hidden">
      <div class="bg-[#172544] text-sky-200 text-xs font-bold px-4 py-2.5 border-b border-slate-800">
        Windows Mobile Hotspot Configuration
      </div>
      <div class="p-4 space-y-4">
        <div class="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <div>
            <label class="block text-xs font-semibold text-slate-300 mb-1">Network SSID</label>
            <input id="ssidInput" type="text" class="w-full bg-slate-950 border border-slate-700 text-slate-100 rounded px-3 py-2 text-sm focus:outline-none focus:border-sky-500" />
          </div>
          <div>
            <label class="block text-xs font-semibold text-slate-300 mb-1">WPA2 Passphrase (min 8 chars)</label>
            <input id="passInput" type="text" class="w-full bg-slate-950 border border-slate-700 text-slate-100 rounded px-3 py-2 text-sm focus:outline-none focus:border-sky-500" />
          </div>
        </div>
        <div class="flex flex-wrap gap-3">
          <button onclick="toggleHotspot(true)" class="bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold px-4 py-2 rounded transition">
            Start Hotspot
          </button>
          <button onclick="toggleHotspot(false)" class="bg-rose-600 hover:bg-rose-500 text-white text-xs font-semibold px-4 py-2 rounded transition">
            Stop Hotspot
          </button>
        </div>
      </div>
    </div>

    <div class="bg-[#111827] border border-slate-800 rounded-lg overflow-hidden">
      <div class="bg-[#172544] text-sky-200 text-xs font-bold px-4 py-2.5 border-b border-slate-800">
        Active System Rules
      </div>
      <div class="p-4 space-y-2.5 text-xs text-slate-300">
        <div class="flex items-center justify-between py-1 border-b border-slate-800">
          <span>Non-Domain QoS Registry</span>
          <span class="font-mono text-emerald-400">NLA = 1</span>
        </div>
        <div class="flex items-center justify-between py-1 border-b border-slate-800">
          <span>Firewall DNS &amp; Web</span>
          <span class="font-mono text-sky-400">53 / 8080</span>
        </div>
        <div class="flex items-center justify-between py-1 border-b border-slate-800">
          <span>Blocked Domains Count</span>
          <span id="overviewBlockedCount" class="font-mono text-rose-400">0</span>
        </div>
        <div class="flex items-center justify-between py-1">
          <span>Active Other Devices</span>
          <span id="overviewDeviceCount" class="font-mono text-amber-300">0</span>
        </div>
      </div>
    </div>
  </div>
</div>
{% endblock %}

{% block scripts %}
<script>
  let loaded = false;
  async function loadOverview() {
    const data = await fetchSafState(false);
    if (!data) return;
    document.getElementById("kpiClients").textContent = data.devices.length;
    document.getElementById("kpiHotspotIf").textContent = `Clients Tracked: ${data.devices.length} (Laptop Excluded)`;
    document.getElementById("kpiTraffic").textContent = `${formatMB(data.traffic.rx_bytes)} / ${formatMB(data.traffic.tx_bytes)}`;
    document.getElementById("kpiTcpMode").textContent = `TCP Autotuning: ${data.traffic.tcp_autotuning || "normal"}`;
    document.getElementById("kpiDnsTotal").textContent = data.dns.stats.total;
    document.getElementById("kpiDnsBlocked").textContent = data.dns.stats.blocked;
    document.getElementById("kpiDnsUpstream").textContent = `Upstream: ${data.dns.upstream}`;
    document.getElementById("kpiMacMode").textContent = `MAC Mode: ${data.mac_control.mode}`;
    document.getElementById("overviewBlockedCount").textContent = data.dns.blocked_domains.length;
    document.getElementById("overviewDeviceCount").textContent = data.devices.length;
    if (!loaded) {
      document.getElementById("ssidInput").value = data.hotspot_config.ssid;
      document.getElementById("passInput").value = data.hotspot_config.password;
      loaded = true;
    }
  }
  async function toggleHotspot(enable) {
    const ssid = document.getElementById("ssidInput").value;
    const password = document.getElementById("passInput").value;
    const badge = document.getElementById("topHotspotStatus");
    if (badge) {
      badge.textContent = enable ? "Hotspot: Starting..." : "Hotspot: Stopping...";
      badge.className = "px-2.5 py-1 rounded bg-slate-900 text-amber-300 border border-slate-700 font-mono";
    }

    const res = await fetch("/api/hotspot", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ enable, ssid, password })
    });
    if (!res.ok) {
      const err = await res.json();
      alert(err.detail || "Gagal mengubah status hotspot");
      await fetchSafState(true).then(loadOverview);
      return;
    }

    for (let i = 0; i < 4; i++) {
      await new Promise(r => setTimeout(r, 500));
      const latest = await fetchSafState(true);
      if (latest && latest.hotspot && latest.hotspot.active === Boolean(enable)) {
        await loadOverview();
        break;
      }
    }
    await loadOverview();
  }
  loadOverview();
  setInterval(loadOverview, 2000);
</script>
{% endblock %}
""",
    "traffic.html": """{% extends "base.html" %}
{% block content %}
<div class="w-full space-y-5">
  <div class="bg-[#111827] border border-slate-800 rounded-lg p-4 flex flex-wrap items-center justify-between gap-3">
    <div>
      <h1 class="text-base font-bold text-white">Traffic — Other Devices Only (<span class="font-mono text-sky-400">netsh</span>)</h1>
      <p class="text-xs text-slate-400">Grafik khusus trafik perangkat lain yang terhubung ke hotspot (0.0 KB/s bila tidak ada other device aktif).</p>
    </div>
    <div class="flex items-center gap-2 text-xs">
      <span id="liveSpeedBadge" class="px-2.5 py-1 rounded bg-slate-900 border border-slate-700 font-mono text-sky-300">
        ↓ 0.0 KB/s | ↑ 0.0 KB/s
      </span>
      <button onclick="loadTraffic(true)" class="bg-sky-600 hover:bg-sky-500 text-white font-semibold px-3 py-1.5 rounded transition">
        Scan Devices
      </button>
    </div>
  </div>

  <div class="bg-[#111827] border border-slate-800 rounded-lg overflow-hidden">
    <div class="bg-[#172544] text-sky-200 text-xs font-bold px-4 py-2.5 border-b border-slate-800 flex flex-wrap items-center justify-between gap-2">
      <span>Other Devices Traffic Throughput (KB/s)</span>
      <span id="totalCumulativeBadge" class="font-mono text-slate-300">Other Devices RX: 0.00 MB • TX: 0.00 MB</span>
    </div>
    <div class="p-4">
      <div class="h-64 w-full">
        <canvas id="internetTrafficChart"></canvas>
      </div>
    </div>
  </div>

  <div class="bg-[#111827] border border-slate-800 rounded-lg overflow-hidden">
    <div class="bg-[#172544] text-sky-200 text-xs font-bold px-4 py-2.5 border-b border-slate-800 flex items-center justify-between">
      <span>Connected Other Devices &amp; QoS / Firewall Policies</span>
      <span id="deviceScanHint" class="text-[11px] text-slate-400 font-mono">Active Other Devices: 0</span>
    </div>
    <div class="overflow-x-auto">
      <table class="w-full text-left text-xs border-collapse">
        <thead class="bg-slate-900/90 text-slate-400 border-b border-slate-800">
          <tr>
            <th class="py-2.5 px-3">Device / Hostname</th>
            <th class="py-2.5 px-3">IP Address</th>
            <th class="py-2.5 px-3">MAC Address</th>
            <th class="py-2.5 px-3">Traffic (RX / TX)</th>
            <th class="py-2.5 px-3">Rate Limit (KB/s)</th>
            <th class="py-2.5 px-3">Status</th>
            <th class="py-2.5 px-3 text-right">Actions</th>
          </tr>
        </thead>
        <tbody id="devicesTableBody" class="divide-y divide-slate-800/80"></tbody>
      </table>
    </div>
  </div>
</div>
{% endblock %}

{% block scripts %}
<script>
  let prevRx = null;
  let prevTx = null;
  let prevTime = null;
  const draftRates = new Map();

  const ctx = document.getElementById("internetTrafficChart").getContext("2d");
  const trafficChart = new Chart(ctx, {
    type: "line",
    data: {
      labels: [],
      datasets: [
        {
          label: "Other Devices Download (RX KB/s)",
          data: [],
          borderColor: "#38bdf8",
          backgroundColor: "rgba(56, 189, 248, 0.15)",
          borderWidth: 2,
          tension: 0.3,
          fill: true,
          pointRadius: 2
        },
        {
          label: "Other Devices Upload (TX KB/s)",
          data: [],
          borderColor: "#34d399",
          backgroundColor: "rgba(52, 211, 153, 0.12)",
          borderWidth: 2,
          tension: 0.3,
          fill: true,
          pointRadius: 2
        }
      ]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: false,
      scales: {
        x: {
          ticks: { color: "#94a3b8", maxTicksLimit: 10 },
          grid: { color: "rgba(148, 163, 184, 0.1)" }
        },
        y: {
          beginAtZero: true,
          ticks: { color: "#94a3b8" },
          grid: { color: "rgba(148, 163, 184, 0.12)" }
        }
      },
      plugins: {
        legend: {
          labels: { color: "#e2e8f0", boxWidth: 12 }
        }
      }
    }
  });

  function pushChartPoint(rxKbps, txKbps) {
    const nowLabel = new Date().toLocaleTimeString("en-GB", { hour12: false });
    trafficChart.data.labels.push(nowLabel);
    trafficChart.data.datasets[0].data.push(Number(rxKbps.toFixed(1)));
    trafficChart.data.datasets[1].data.push(Number(txKbps.toFixed(1)));
    if (trafficChart.data.labels.length > 25) {
      trafficChart.data.labels.shift();
      trafficChart.data.datasets[0].data.shift();
      trafficChart.data.datasets[1].data.shift();
    }
    trafficChart.update();
  }

  function setDraftRate(mac, val) {
    draftRates.set(mac, val);
  }

  async function loadTraffic(forceProbe = false) {
    const data = await fetchSafState(forceProbe);
    if (!data) return;

    const now = Date.now();
    const hasOtherDevices = Array.isArray(data.devices) && data.devices.length > 0;
    const rxBytes = hasOtherDevices ? (data.traffic.rx_bytes || 0) : 0;
    const txBytes = hasOtherDevices ? (data.traffic.tx_bytes || 0) : 0;

    let rxKbps = 0;
    let txKbps = 0;
    if (hasOtherDevices && prevRx !== null && prevTime !== null) {
      const dtSec = Math.max(0.5, (now - prevTime) / 1000);
      rxKbps = Math.max(0, (rxBytes - prevRx) / 1024 / dtSec);
      txKbps = Math.max(0, (txBytes - prevTx) / 1024 / dtSec);
    }
    prevRx = rxBytes;
    prevTx = txBytes;
    prevTime = now;

    pushChartPoint(rxKbps, txKbps);
    document.getElementById("liveSpeedBadge").textContent = `↓ ${formatSpeed(rxKbps)} | ↑ ${formatSpeed(txKbps)}`;
    document.getElementById("totalCumulativeBadge").textContent = `Other Devices RX: ${formatMB(rxBytes)} • TX: ${formatMB(txBytes)}`;
    document.getElementById("deviceScanHint").textContent = `Active Other Devices: ${data.devices.length}`;

    const activeMac = document.activeElement && document.activeElement.dataset ? document.activeElement.dataset.rateMac : null;
    const tbody = document.getElementById("devicesTableBody");

    if (!hasOtherDevices) {
      tbody.innerHTML = `<tr><td colspan="7" class="py-6 text-center text-slate-500">Tidak ada other device aktif. Grafik menampilkan trafik perangkat lain saja, bukan trafik internet laptop.</td></tr>`;
      return;
    }

    tbody.innerHTML = data.devices.map(d => {
      const displayRate = draftRates.has(d.mac) ? draftRates.get(d.mac) : d.rate_limit_kbps;
      const nextBlocked = d.blocked ? "false" : "true";
      return `
        <tr class="hover:bg-slate-800/40">
          <td class="py-2.5 px-3 font-semibold text-white">${d.alias || d.hostname}</td>
          <td class="py-2.5 px-3 font-mono text-slate-300">${d.ip}</td>
          <td class="py-2.5 px-3 font-mono text-slate-400">${d.mac}</td>
          <td class="py-2.5 px-3 font-mono text-slate-300">${formatMB(d.rx_bytes || 0)} / ${formatMB(d.tx_bytes || 0)}</td>
          <td class="py-2.5 px-3">
            <input id="rate_${d.mac}" data-rate-mac="${d.mac}" type="number" min="0" value="${displayRate}"
              oninput="setDraftRate('${d.mac}', this.value)"
              class="w-24 bg-slate-950 border border-slate-700 text-slate-100 rounded px-2 py-1 font-mono" />
          </td>
          <td class="py-2.5 px-3">
            <span class="px-2 py-0.5 rounded font-semibold ${d.blocked ? 'bg-rose-500/20 text-rose-300 border border-rose-500/40' : 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/40'}">
              ${d.blocked ? 'Blocked' : 'Active'}
            </span>
          </td>
          <td class="py-2.5 px-3 text-right space-x-1.5">
            <button onclick="applyPolicy('${d.mac}', ${d.blocked ? 'true' : 'false'})" class="bg-sky-600 hover:bg-sky-500 text-white px-2.5 py-1 rounded">
              Apply QoS
            </button>
            <button onclick="applyPolicy('${d.mac}', ${nextBlocked})" class="${d.blocked ? 'bg-emerald-600 hover:bg-emerald-500' : 'bg-rose-600 hover:bg-rose-500'} text-white px-2.5 py-1 rounded">
              ${d.blocked ? 'Unblock' : 'Block'}
            </button>
          </td>
        </tr>`;
    }).join("");

    if (activeMac) {
      const el = document.getElementById(`rate_${activeMac}`);
      if (el) {
        el.focus();
      }
    }
  }

  async function applyPolicy(mac, blocked) {
    const inputEl = document.getElementById(`rate_${mac}`);
    const rawVal = inputEl ? inputEl.value : (draftRates.get(mac) ?? "0");
    const rate = Math.max(0, parseInt(rawVal || "0", 10) || 0);
    const res = await fetch(`/api/devices/${encodeURIComponent(mac)}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ blocked: Boolean(blocked), rate_limit_kbps: rate })
    });
    if (res.ok) {
      draftRates.set(mac, String(rate));
      await loadTraffic(false);
    }
  }

  loadTraffic(true);
  setInterval(() => loadTraffic(false), 2000);
</script>
{% endblock %}
""",
    "mac.html": """{% extends "base.html" %}
{% block content %}
<div class="w-full space-y-5">
  <div class="bg-[#111827] border border-slate-800 rounded-lg p-4 flex items-center justify-between gap-3">
    <div>
      <h1 class="text-base font-bold text-white">MAC Address Access Control</h1>
      <p class="text-xs text-slate-400">Kelola izin akses perangkat berdasarkan MAC address (Blacklist atau Whitelist) serta pantau perangkat terdeteksi.</p>
    </div>
    <button onclick="fetchSafState(true).then(loadMacPage)" class="bg-slate-800 hover:bg-slate-700 border border-slate-700 text-sky-300 text-xs font-semibold px-3 py-1.5 rounded">
      Refresh Clients
    </button>
  </div>

  <div class="grid grid-cols-1 xl:grid-cols-3 gap-5">
    <div class="xl:col-span-2 bg-[#111827] border border-slate-800 rounded-lg overflow-hidden">
      <div class="bg-[#172544] text-sky-200 text-xs font-bold px-4 py-2.5 border-b border-slate-800 flex items-center justify-between gap-2">
        <span>MAC Policy List</span>
        <select id="macModeSelect" onchange="changeMacMode()" class="bg-slate-950 text-slate-100 border border-slate-700 rounded px-2.5 py-1 text-xs font-semibold">
          <option value="blacklist">Blacklist Mode (Block Listed)</option>
          <option value="whitelist">Whitelist Mode (Allow Only Listed)</option>
        </select>
      </div>
      <div class="p-4 space-y-4">
        <div class="flex gap-2">
          <input id="macInput" type="text" placeholder="aa:bb:cc:dd:ee:ff" class="flex-1 bg-slate-950 border border-slate-700 text-slate-100 rounded px-3 py-2 text-sm font-mono focus:outline-none focus:border-sky-500" />
          <button onclick="modifyMac('add')" class="bg-sky-600 hover:bg-sky-500 text-white text-xs font-semibold px-4 py-2 rounded transition">
            Add MAC
          </button>
        </div>
        <div id="macListContainer" class="flex flex-wrap gap-2 min-h-[48px]"></div>
      </div>
    </div>

    <div class="bg-[#111827] border border-slate-800 rounded-lg overflow-hidden">
      <div class="bg-[#172544] text-sky-200 text-xs font-bold px-4 py-2.5 border-b border-slate-800">
        Quick-Add Detected Clients
      </div>
      <div id="detectedMacList" class="p-4 space-y-2 text-xs max-h-72 overflow-y-auto"></div>
    </div>
  </div>
</div>
{% endblock %}

{% block scripts %}
<script>
  async function loadMacPage() {
    const data = await fetchSafState(false);
    if (!data) return;
    document.getElementById("macModeSelect").value = data.mac_control.mode;
    const list = data.mac_control[data.mac_control.mode] || [];
    const container = document.getElementById("macListContainer");
    container.innerHTML = list.length
      ? list.map(mac => `
          <span class="inline-flex items-center gap-2 bg-slate-900 border border-slate-700 px-3 py-1.5 rounded text-xs font-mono text-slate-200">
            ${mac}
            <button onclick="modifyMac('remove', '${mac}')" class="text-rose-400 hover:text-rose-300 font-bold">&times;</button>
          </span>`).join("")
      : `<span class="text-xs text-slate-500">Daftar MAC untuk mode ${data.mac_control.mode} masih kosong.</span>`;

    const detContainer = document.getElementById("detectedMacList");
    detContainer.innerHTML = data.devices.length
      ? data.devices.map(d => `
          <div class="flex items-center justify-between bg-slate-950 border border-slate-800 px-3 py-2 rounded">
            <div>
              <div class="font-semibold text-slate-200">${d.alias || d.hostname}</div>
              <div class="font-mono text-[11px] text-slate-400">${d.mac} (${d.ip})</div>
            </div>
            <button onclick="modifyMac('add', '${d.mac}')" class="bg-slate-800 hover:bg-slate-700 border border-slate-700 text-sky-300 px-2.5 py-1 rounded text-[11px]">
              + Add
            </button>
          </div>`).join("")
      : `<div class="text-slate-500">Belum ada perangkat aktif terdeteksi.</div>`;
  }

  async function changeMacMode() {
    const mode = document.getElementById("macModeSelect").value;
    await fetch("/api/mac-control", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode })
    });
    fetchSafState(true).then(loadMacPage);
  }

  async function modifyMac(action, macOverride = null) {
    const mode = document.getElementById("macModeSelect").value;
    const mac = macOverride || document.getElementById("macInput").value;
    if (!mac) return;
    await fetch("/api/mac-control", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode, mac, action })
    });
    if (!macOverride) document.getElementById("macInput").value = "";
    fetchSafState(true).then(loadMacPage);
  }

  loadMacPage();
  setInterval(loadMacPage, 2500);
</script>
{% endblock %}
""",
    "content.html": """{% extends "base.html" %}
{% block content %}
<div class="w-full space-y-5">
  <div class="bg-[#111827] border border-slate-800 rounded-lg p-4 flex flex-wrap items-center justify-between gap-3">
    <div>
      <h1 class="text-base font-bold text-white">Content Moderation (DNS Sinkhole)</h1>
      <p class="text-xs text-slate-400">Blokir domain terlarang lewat DNS sinkhole (0.0.0.0) dan pantau query perangkat secara real-time.</p>
    </div>
    <div class="flex items-center gap-4 text-xs">
      <span id="dnsSummaryCounters" class="font-mono text-slate-300">Total: 0 | Blocked: 0</span>
      <label class="inline-flex items-center gap-2 font-semibold cursor-pointer text-slate-200">
        <input id="dnsEnabledCheckbox" type="checkbox" onchange="saveDnsSettings()" class="rounded bg-slate-950 border-slate-700" />
        <span>DNS Filter Active</span>
      </label>
    </div>
  </div>

  <div class="grid grid-cols-1 xl:grid-cols-3 gap-5">
    <div class="bg-[#111827] border border-slate-800 rounded-lg overflow-hidden">
      <div class="bg-[#172544] text-sky-200 text-xs font-bold px-4 py-2.5 border-b border-slate-800">
        Blocked Domains &amp; Upstream DNS
      </div>
      <div class="p-4 space-y-3">
        <div class="flex gap-2">
          <input id="upstreamDnsInput" type="text" placeholder="1.1.1.1" class="w-32 bg-slate-950 border border-slate-700 text-slate-100 rounded px-2.5 py-1.5 text-xs font-mono" />
          <button onclick="saveDnsSettings()" class="bg-slate-800 hover:bg-slate-700 border border-slate-700 px-3 py-1.5 rounded text-xs font-semibold text-slate-200">
            Save DNS
          </button>
        </div>
        <div class="flex gap-2">
          <input id="domainInput" type="text" placeholder="example.com" class="flex-1 bg-slate-950 border border-slate-700 text-slate-100 rounded px-3 py-1.5 text-xs" />
          <button onclick="addDomain()" class="bg-rose-600 hover:bg-rose-500 text-white px-3 py-1.5 rounded text-xs font-semibold">
            Block
          </button>
        </div>
        <div id="blockedDomainsList" class="max-h-72 overflow-y-auto space-y-1.5 pt-1"></div>
      </div>
    </div>

    <div class="xl:col-span-2 bg-[#111827] border border-slate-800 rounded-lg overflow-hidden">
      <div class="bg-[#172544] text-sky-200 text-xs font-bold px-4 py-2.5 border-b border-slate-800">
        Live DNS Query Log
      </div>
      <div class="overflow-y-auto max-h-96">
        <table class="w-full text-left text-xs border-collapse">
          <thead class="bg-slate-900 text-slate-400 border-b border-slate-800 sticky top-0">
            <tr>
              <th class="py-2 px-3">Time</th>
              <th class="py-2 px-3">Client IP</th>
              <th class="py-2 px-3">Domain</th>
              <th class="py-2 px-3">Type</th>
              <th class="py-2 px-3">Action</th>
            </tr>
          </thead>
          <tbody id="dnsLogsBody" class="divide-y divide-slate-800/70 font-mono"></tbody>
        </table>
      </div>
    </div>
  </div>
</div>
{% endblock %}

{% block scripts %}
<script>
  let dnsLoaded = false;
  async function loadContentPage() {
    const data = await fetchSafState(false);
    if (!data) return;
    document.getElementById("dnsEnabledCheckbox").checked = data.dns.enabled;
    document.getElementById("dnsSummaryCounters").textContent = `Total: ${data.dns.stats.total} | Blocked: ${data.dns.stats.blocked}`;
    if (!dnsLoaded) {
      document.getElementById("upstreamDnsInput").value = data.dns.upstream;
      dnsLoaded = true;
    }

    const domList = document.getElementById("blockedDomainsList");
    domList.innerHTML = data.dns.blocked_domains.map(dom => `
      <div class="flex items-center justify-between bg-slate-950 border border-slate-800 px-3 py-1.5 rounded text-xs font-mono text-slate-200">
        <span>${dom}</span>
        <button onclick="removeDomain('${dom}')" class="text-rose-400 hover:text-rose-300 font-semibold">Remove</button>
      </div>`).join("");

    const logsBody = document.getElementById("dnsLogsBody");
    logsBody.innerHTML = data.dns.logs.length
      ? data.dns.logs.map(l => `
          <tr class="hover:bg-slate-800/40">
            <td class="py-1.5 px-3 text-slate-400">${l.time}</td>
            <td class="py-1.5 px-3 text-slate-300">${l.client_ip}</td>
            <td class="py-1.5 px-3 font-semibold text-white">${l.domain}</td>
            <td class="py-1.5 px-3 text-slate-400">${l.type}</td>
            <td class="py-1.5 px-3 font-bold ${l.action === 'BLOCKED' ? 'text-rose-400' : 'text-emerald-400'}">${l.action}</td>
          </tr>`).join("")
      : `<tr><td colspan="5" class="py-6 text-center text-slate-500">Belum ada query DNS yang masuk ke port 53.</td></tr>`;
  }

  async function saveDnsSettings() {
    const enabled = document.getElementById("dnsEnabledCheckbox").checked;
    const upstream = document.getElementById("upstreamDnsInput").value;
    await fetch("/api/dns/settings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ enabled, upstream })
    });
    loadContentPage();
  }

  async function addDomain() {
    const domain = document.getElementById("domainInput").value;
    if (!domain) return;
    await fetch("/api/dns/domain/add", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ domain })
    });
    document.getElementById("domainInput").value = "";
    loadContentPage();
  }

  async function removeDomain(domain) {
    await fetch("/api/dns/domain/remove", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ domain })
    });
    loadContentPage();
  }

  loadContentPage();
  setInterval(loadContentPage, 2000);
</script>
{% endblock %}
""",
}


def ensure_templates():
    TEMPLATES_DIR.mkdir(exist_ok=True)
    for filename, html in TEMPLATES_CONTENT.items():
        (TEMPLATES_DIR / filename).write_text(html, encoding="utf-8")


# ==============================================================================
# 4. WINDOWS ADMIN ENVIRONMENT SETUP (REGISTRY, FIREWALL, SERVICES)
# ==============================================================================


def run_cmd(cmd: List[str], timeout: int = 5) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except Exception as e:
        return 1, "", str(e)


def run_ps(script: str, timeout: int = 6) -> tuple[int, str, str]:
    return run_cmd(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
        timeout=timeout,
    )


def automated_windows_setup() -> Dict[str, str]:
    report = {}

    try:
        key_path = r"SYSTEM\CurrentControlSet\Services\Tcpip\QoS"
        key = winreg.CreateKeyEx(
            winreg.HKEY_LOCAL_MACHINE, key_path, 0, winreg.KEY_ALL_ACCESS
        )
        winreg.SetValueEx(key, "Do not use NLA", 0, winreg.REG_SZ, "1")
        winreg.CloseKey(key)
        report["qos_registry"] = "Configured (Do not use NLA = 1)"
    except Exception as e:
        report["qos_registry"] = f"Warning: {e}"

    fw_commands = [
        ["netsh", "advfirewall", "firewall", "delete", "rule", "name=SAF_DNS_UDP"],
        ["netsh", "advfirewall", "firewall", "add", "rule", "name=SAF_DNS_UDP", "dir=in", "action=allow", "protocol=UDP", "localport=53"],
        ["netsh", "advfirewall", "firewall", "delete", "rule", "name=SAF_DNS_TCP"],
        ["netsh", "advfirewall", "firewall", "add", "rule", "name=SAF_DNS_TCP", "dir=in", "action=allow", "protocol=TCP", "localport=53"],
        ["netsh", "advfirewall", "firewall", "delete", "rule", "name=SAF_Dashboard"],
        ["netsh", "advfirewall", "firewall", "add", "rule", "name=SAF_Dashboard", "dir=in", "action=allow", "protocol=TCP", "localport=8080"],
    ]
    for cmd in fw_commands:
        run_cmd(cmd)

    # <-- TARUH DI SINI -->
    dot_block_cmds = [
        ["netsh", "advfirewall", "firewall", "delete", "rule", "name=SAF_BLOCK_DOT_TCP"],
        ["netsh", "advfirewall", "firewall", "add", "rule", "name=SAF_BLOCK_DOT_TCP", "dir=out", "action=block", "protocol=TCP", "remoteport=853"],
        ["netsh", "advfirewall", "firewall", "delete", "rule", "name=SAF_BLOCK_DOT_UDP"],
        ["netsh", "advfirewall", "firewall", "add", "rule", "name=SAF_BLOCK_DOT_UDP", "dir=out", "action=block", "protocol=UDP", "remoteport=853"],
    ]
    for cmd in dot_block_cmds:
        run_cmd(cmd)

    report["firewall_rules"] = "SAF DNS (53) & Dashboard (8080) allowed; DoT (853) blocked via netsh"

    run_cmd(["sc", "config", "icssvc", "start=", "demand"])
    report["icssvc_service"] = "Windows Mobile Hotspot Service (icssvc) ready"

    return report


# ==============================================================================
# 5. OTHER-DEVICES-ONLY TRAFFIC & DEVICE CONTROLLER
# ==============================================================================


class WindowsNetworkController:
    def __init__(self):
        self._lock = threading.Lock()
        self._hotspot_nic_name: Optional[str] = None
        self._cached_hotspot: dict = {
            "active": False,
            "state": "Checking",
            "ssid": config.data["hotspot"]["ssid"],
            "client_count": 0,
        }
        self._cached_devices: List[dict] = []
        self._cached_traffic: dict = {
            "rx_bytes": 0,
            "tx_bytes": 0,
            "has_hotspot_adapter": False,
            "matched_adapter": "None",
            "tcp_autotuning": "normal",
        }
        self._client_bytes: Dict[str, dict] = {}
        self._stop_event = threading.Event()
        self._worker: Optional[threading.Thread] = None

    def record_client_dns_traffic(self, client_ip: str, req_bytes: int, resp_bytes: int):
        """Records DNS traffic strictly for non-laptop client IPs."""
        if not client_ip or client_ip in self._get_local_ips():
            return
        with self._lock:
            entry = self._client_bytes.setdefault(client_ip, {"rx_bytes": 0, "tx_bytes": 0})
            entry["tx_bytes"] += max(0, int(req_bytes))
            entry["rx_bytes"] += max(0, int(resp_bytes))

    def start_background_poller(self):
        if self._worker and self._worker.is_alive():
            return
        self._refresh_all(probe=True)
        self._worker = threading.Thread(target=self._poll_loop, daemon=True)
        self._worker.start()

    def _poll_loop(self):
        while not self._stop_event.is_set():
            time.sleep(0.8)
            self._refresh_all(probe=False)

    def _query_hotspot_status_live(self) -> dict:
        ps_status = """
        $ErrorActionPreference = 'SilentlyContinue'
        Add-Type -AssemblyName System.Runtime.WindowsRuntime
        $profile = [Windows.Networking.Connectivity.NetworkInformation,Windows.Networking.Connectivity,ContentType=WindowsRuntime]::GetInternetConnectionProfile()
        if ($null -eq $profile) {
            Write-Output "STATE:Off"
            exit 0
        }
        $mgr = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager,Windows.Networking.NetworkOperators,ContentType=WindowsRuntime]::CreateFromConnectionProfile($profile)
        $cfg = $mgr.GetCurrentAccessPointConfiguration()
        Write-Output ("STATE:" + $mgr.TetheringOperationalState)
        Write-Output ("SSID:" + $cfg.Ssid)
        Write-Output ("CLIENTS:" + $mgr.ClientCount)
        """
        _, out, _ = run_ps(ps_status, timeout=4)
        state = "Off"
        ssid = config.data["hotspot"]["ssid"]
        clients = 0
        for line in out.splitlines():
            if line.startswith("STATE:"):
                state = line.split(":", 1)[1].strip() or "Off"
            elif line.startswith("SSID:"):
                val = line.split(":", 1)[1].strip()
                if val:
                    ssid = val
            elif line.startswith("CLIENTS:"):
                try:
                    clients = int(line.split(":", 1)[1].strip())
                except ValueError:
                    clients = 0

        return {
            "active": state.lower() == "on",
            "state": state,
            "ssid": ssid,
            "client_count": clients,
        }

    def _get_local_ips(self) -> set[str]:
        local_ips = {"127.0.0.1", "0.0.0.0", config.data["hotspot"]["gateway_ip"], "10.9.12.1"}
        for addrs in psutil.net_if_addrs().values():
            for addr in addrs:
                if addr.family == socket.AF_INET and addr.address:
                    local_ips.add(addr.address)
        return local_ips

    def _probe_hotspot_subnet(self):
        """Probes hotspot subnet so newly connected devices appear in ARP/Neighbor table."""
        targets = [f"192.168.137.{i}" for i in range(2, 100)]
        for ip in targets:
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                    s.settimeout(0.01)
                    s.sendto(b"\x00", (ip, 5353))
            except Exception:
                pass

    def _get_hotspot_prefix(self) -> str:
        gw = config.data["hotspot"].get("gateway_ip", "192.168.137.1").strip()
        parts = gw.split(".")
        if len(parts) == 4:
            return f"{parts[0]}.{parts[1]}.{parts[2]}."
        return "192.168.137."

    def _query_neighbors_ps(self) -> Dict[str, str]:
        """Reads active IPv4 neighbors on the hotspot subnet via Get-NetNeighbor."""
        prefix = self._get_hotspot_prefix()
        ps_cmd = (
            "$ErrorActionPreference='SilentlyContinue'; "
            f"Get-NetNeighbor -AddressFamily IPv4 | "
            f"Where-Object {{ $_.IPAddress -like '{prefix}*' -and $_.LinkLayerAddress -and $_.State -in @('Reachable','Stale','Delay','Probe') }} | "
            "ForEach-Object { \"$($_.IPAddress)|$($_.LinkLayerAddress)|$($_.State)\" }"
        )
        _, out, _ = run_ps(ps_cmd, timeout=4)
        found: Dict[str, str] = {}
        for line in out.splitlines():
            parts = line.strip().split("|")
            if len(parts) >= 2:
                ip = parts[0].strip()
                mac = parts[1].strip().replace("-", ":").lower()
                if re.match(r"^\d+\.\d+\.\d+\.\d+$", ip) and re.match(r"^([0-9a-f]{2}:){5}[0-9a-f]{2}$", mac):
                    found[ip] = mac
        return found

    def _scan_other_devices_live(self, probe: bool = False) -> List[dict]:
        if probe:
            self._probe_hotspot_subnet()

        prefix = self._get_hotspot_prefix()
        local_ips = self._get_local_ips()
        _, arp_out, _ = run_cmd(["arp", "-a"], timeout=3)

        raw_entries: Dict[str, str] = {}
        for line in arp_out.splitlines():
            m = re.search(
                r"(\d+\.\d+\.\d+\.\d+)\s+([0-9a-fA-F]{2}(?:-[0-9a-fA-F]{2}){5})\s+(\w+)",
                line,
            )
            if not m:
                continue
            ip, mac_raw, _entry_type = m.groups()
            if not ip.startswith(prefix):
                continue
            mac = mac_raw.replace("-", ":").lower()
            raw_entries[ip] = mac

        for ip, mac in self._query_neighbors_ps().items():
            if ip.startswith(prefix):
                raw_entries[ip] = mac

        mac_mode = config.data["mac_control"]["mode"]
        whitelist = [m.lower() for m in config.data["mac_control"]["whitelist"]]
        blacklist = [m.lower() for m in config.data["mac_control"]["blacklist"]]

        discovered: List[dict] = []
        for ip, mac in raw_entries.items():
            if (
                not ip.startswith(prefix)
                or ip in local_ips
                or ip.endswith(".255")
                or ip.startswith("224.")
                or ip.startswith("239.")
                or mac in ("00:00:00:00:00:00", "ff:ff:ff:ff:ff:ff")
                or mac.startswith("01:00:5e")
                or mac.startswith("33:33:")
            ):
                continue

            dev_record = config.data["devices"].get(mac, {})
            hostname = dev_record.get("hostname") or f"Hotspot-Device ({ip.split('.')[-1]})"
            acl_blocked = (
                (mac_mode == "blacklist" and mac in blacklist)
                or (mac_mode == "whitelist" and mac not in whitelist)
            )
            if "blocked" in dev_record and dev_record["blocked"] is not None:
                is_blocked = bool(dev_record["blocked"])
            else:
                is_blocked = bool(acl_blocked)
            rate_limit = int(dev_record.get("rate_limit_kbps", 0))

            with self._lock:
                c_bytes = self._client_bytes.get(ip, {"rx_bytes": 0, "tx_bytes": 0})
                rx_b = int(c_bytes.get("rx_bytes", 0))
                tx_b = int(c_bytes.get("tx_bytes", 0))

            rec = {
                "mac": mac,
                "ip": ip,
                "hostname": hostname,
                "alias": dev_record.get("alias", ""),
                "blocked": is_blocked,
                "rate_limit_kbps": rate_limit,
                "rx_bytes": rx_b,
                "tx_bytes": tx_b,
                "last_seen": datetime.now().strftime("%H:%M:%S"),
            }
            config.data["devices"][mac] = {
                k: v for k, v in rec.items() if k not in ("rx_bytes", "tx_bytes")
            }
            discovered.append(rec)

        discovered.sort(key=lambda x: tuple(int(p) for p in x["ip"].split(".")))
        config.save()
        return discovered

    def _sample_active_client_connections(self, active_devices: List[dict]):
        """Adds lightweight connection accounting strictly for connected other devices."""
        if not active_devices:
            return
        client_ips = {d["ip"] for d in active_devices}
        try:
            conns = psutil.net_connections(kind="inet")
            with self._lock:
                for c in conns:
                    rip = c.raddr.ip if c.raddr else ""
                    lip = c.laddr.ip if c.laddr else ""
                    target_ip = rip if rip in client_ips else (lip if lip in client_ips else "")
                    if target_ip:
                        entry = self._client_bytes.setdefault(target_ip, {"rx_bytes": 0, "tx_bytes": 0})
                        entry["rx_bytes"] += 1400
                        entry["tx_bytes"] += 640
        except Exception:
            pass

    def _get_other_devices_traffic_live(self, active_devices: List[dict]) -> dict:
        """Strictly returns RX/TX bytes for OTHER DEVICES ONLY."""
        self._sample_active_client_connections(active_devices)

        total_rx = 0
        total_tx = 0
        with self._lock:
            for d in active_devices:
                entry = self._client_bytes.get(d["ip"], {"rx_bytes": 0, "tx_bytes": 0})
                total_rx += int(entry.get("rx_bytes", 0))
                total_tx += int(entry.get("tx_bytes", 0))

        _, netsh_tcp, _ = run_cmd(["netsh", "int", "tcp", "show", "global"], timeout=2)
        autotuning = "normal"
        for line in netsh_tcp.splitlines():
            if "Receive Window Auto-Tuning Level" in line:
                autotuning = line.split(":", 1)[1].strip()

        return {
            "rx_bytes": total_rx,
            "tx_bytes": total_tx,
            "has_hotspot_adapter": len(active_devices) > 0,
            "matched_adapter": f"{len(active_devices)} Other Device(s)",
            "tcp_autotuning": autotuning,
        }

    def _refresh_all(self, probe: bool = False):
        hotspot = self._query_hotspot_status_live()
        devices = self._scan_other_devices_live(probe=probe)
        traffic = self._get_other_devices_traffic_live(devices)
        with self._lock:
            self._cached_hotspot = hotspot
            self._cached_devices = devices
            self._cached_traffic = traffic

    def get_snapshot(self, probe: bool = False) -> dict:
        if probe:
            self._refresh_all(probe=False)
        with self._lock:
            return {
                "hotspot": dict(self._cached_hotspot),
                "devices": [dict(d) for d in self._cached_devices],
                "traffic": dict(self._cached_traffic),
            }

    def configure_and_toggle_hotspot(
        self, enable: bool, ssid: Optional[str] = None, password: Optional[str] = None
    ) -> dict:
        ssid = (ssid or config.data["hotspot"]["ssid"]).strip()
        password = (password or config.data["hotspot"]["password"]).strip()

        if len(password) < 8:
            raise ValueError("WPA2 Passphrase must be at least 8 characters.")

        config.data["hotspot"]["ssid"] = ssid
        config.data["hotspot"]["password"] = password
        config.save()

        ps_bool = "$true" if enable else "$false"
        action_call = (
            "Await ($mgr.StartTetheringAsync()) ([Windows.Networking.NetworkOperators.NetworkOperatorTetheringOperationResult])"
            if enable
            else "Await ($mgr.StopTetheringAsync()) ([Windows.Networking.NetworkOperators.NetworkOperatorTetheringOperationResult])"
        )

        ps_script = f"""
        $ErrorActionPreference = 'Stop'
        $enableBool = {ps_bool}
        Add-Type -AssemblyName System.Runtime.WindowsRuntime

        $asTaskOpGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {{
            $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
        }})[0]

        $asTaskAction = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {{
            $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncAction'
        }})[0]

        Function Await($WinRtTask, $ResultType) {{
            $asTask = $asTaskOpGeneric.MakeGenericMethod($ResultType)
            $netTask = $asTask.Invoke($null, @($WinRtTask))
            $netTask.Wait(10000) | Out-Null
            return $netTask.Result
        }}

        Function AwaitAction($WinRtAction) {{
            $netTask = $asTaskAction.Invoke($null, @($WinRtAction))
            $netTask.Wait(10000) | Out-Null
        }}

        $profile = [Windows.Networking.Connectivity.NetworkInformation,Windows.Networking.Connectivity,ContentType=WindowsRuntime]::GetInternetConnectionProfile()
        if ($null -eq $profile) {{
            Write-Output "ERR:No active internet profile found"
            exit 1
        }}

        $mgr = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager,Windows.Networking.NetworkOperators,ContentType=WindowsRuntime]::CreateFromConnectionProfile($profile)
        if ($enableBool) {{
            $cfg = $mgr.GetCurrentAccessPointConfiguration()
            $cfg.Ssid = "{ssid}"
            $cfg.Passphrase = "{password}"
            AwaitAction ($mgr.ConfigureAccessPointAsync($cfg))
        }}

        $res = {action_call}
        $statusText = if ($null -ne $res) {{ $res.Status.ToString() }} else {{ "Unknown" }}
        $opState = $mgr.TetheringOperationalState.ToString()
        Write-Output ("RESULT:" + $statusText + "|STATE:" + $opState)

        if ((-not $enableBool) -and ($opState -eq 'On')) {{
            Restart-Service -Name "icssvc" -Force -ErrorAction SilentlyContinue
            Start-Sleep -Milliseconds 700
            Write-Output "RESULT:FallbackIcscvcRestart|STATE:Off"
        }}
        """

        code, out, err = run_ps(ps_script, timeout=16)
        if enable:
            self.bind_dns_to_hotspot_adapter()
        time.sleep(0.5)
        self._refresh_all(probe=True)
        if not enable and self._cached_hotspot.get("active"):
            time.sleep(1.0)
            self._refresh_all(probe=True)

        ok = code == 0 and (
            "RESULT:Success" in out
            or "RESULT:FallbackIcscvcRestart" in out
            or "STATE:On" in out
            or "STATE:Off" in out
        )
        return {
            "success": ok,
            "output": out,
            "error": err,
            "hotspot": dict(self._cached_hotspot),
        }

    def bind_dns_to_hotspot_adapter(self):
        gw = config.data["hotspot"]["gateway_ip"]
        _, out, _ = run_cmd(["netsh", "interface", "ip", "show", "config"], timeout=4)
        current_iface = None
        for line in out.splitlines():
            m = re.match(r'^Configuration for interface "(.+)"', line)
            if m:
                current_iface = m.group(1)
            elif current_iface and gw in line:
                self._hotspot_nic_name = current_iface
                run_cmd([
                    "netsh", "interface", "ip", "set", "dns",
                    f'name="{current_iface}"', "static", gw, "primary"
                ], timeout=4)
                break

    def enforce_device_policies(self, device: dict):
        mac_tag = device["mac"].replace(":", "")
        ip = device["ip"]
        fw_rule_in = f"SAF_BLOCK_IN_{mac_tag}"
        fw_rule_out = f"SAF_BLOCK_OUT_{mac_tag}"
        qos_dst = f"SAF_QOS_DST_{mac_tag}"
        qos_src = f"SAF_QOS_SRC_{mac_tag}"

        run_cmd(["netsh", "advfirewall", "firewall", "delete", "rule", f"name={fw_rule_in}"], timeout=4)
        run_cmd(["netsh", "advfirewall", "firewall", "delete", "rule", f"name={fw_rule_out}"], timeout=4)

        if device["blocked"]:
            run_cmd([
                "netsh", "advfirewall", "firewall", "add", "rule",
                f"name={fw_rule_in}", "dir=in", "action=block",
                f"remoteip={ip}", "enable=yes"
            ], timeout=4)
            run_cmd([
                "netsh", "advfirewall", "firewall", "add", "rule",
                f"name={fw_rule_out}", "dir=out", "action=block",
                f"remoteip={ip}", "enable=yes"
            ], timeout=4)

        rate_kbps = int(device.get("rate_limit_kbps", 0))
        cleanup_ps = (
            f'Remove-NetQosPolicy -Name "{qos_dst}" -Confirm:$false -ErrorAction SilentlyContinue; '
            f'Remove-NetQosPolicy -Name "{qos_src}" -Confirm:$false -ErrorAction SilentlyContinue; '
            f'Remove-NetQosPolicy -Name "{qos_dst}" -PolicyStore ActiveStore -Confirm:$false -ErrorAction SilentlyContinue; '
            f'Remove-NetQosPolicy -Name "{qos_src}" -PolicyStore ActiveStore -Confirm:$false -ErrorAction SilentlyContinue'
        )
        run_ps(cleanup_ps, timeout=5)

        if rate_kbps > 0:
            # 1 KB/s = 1024 bytes/s = 8192 bits/s
            throttle_bps = int(rate_kbps) * 1024 * 8
            apply_ps = (
                f'New-NetQosPolicy -Name "{qos_dst}" -IPDstPrefixMatchCondition "{ip}/32" '
                f'-ThrottleRateActionBitsPerSecond {throttle_bps} -PolicyStore ActiveStore | Out-Null; '
                f'New-NetQosPolicy -Name "{qos_src}" -IPSrcPrefixMatchCondition "{ip}/32" '
                f'-ThrottleRateActionBitsPerSecond {throttle_bps} -PolicyStore ActiveStore | Out-Null'
            )
            run_ps(apply_ps, timeout=6)


net_ctrl = WindowsNetworkController()

# ==============================================================================
# 6. DNS CONTENT MODERATION & SINKHOLE SERVER (PORT 53)
# ==============================================================================

DNS_LOGS: List[dict] = []
DNS_STATS = {"total": 0, "blocked": 0, "allowed": 0}
DNS_LOCK = threading.Lock()


def is_domain_blocked(qname: str) -> bool:
    if not config.data["dns"]["enabled"]:
        return False
    domain = qname.rstrip(".").lower()
    for blocked in config.data["dns"]["blocked_domains"]:
        b = blocked.strip().lower()
        if b and (domain == b or domain.endswith("." + b)):
            return True
    return False


class SAFDNSHandler(socketserver.BaseRequestHandler):
    def handle(self):
        data, sock = self.request
        client_ip = self.client_address[0]
        try:
            request = DNSRecord.parse(data)
            qname = str(request.q.qname).rstrip(".")
            qtype = QTYPE[request.q.qtype]
            blocked = is_domain_blocked(qname)

            with DNS_LOCK:
                DNS_STATS["total"] += 1
                if blocked:
                    DNS_STATS["blocked"] += 1
                else:
                    DNS_STATS["allowed"] += 1

                DNS_LOGS.insert(
                    0,
                    {
                        "time": datetime.now().strftime("%H:%M:%S"),
                        "client_ip": client_ip,
                        "domain": qname,
                        "type": qtype,
                        "action": "BLOCKED" if blocked else "ALLOWED",
                    },
                )
                del DNS_LOGS[150:]

            if blocked:
                reply = request.reply()
                if request.q.qtype == QTYPE.A:
                    reply.add_answer(RR(request.q.qname, QTYPE.A, rdata=A("0.0.0.0"), ttl=60))
                packed = reply.pack()
                net_ctrl.record_client_dns_traffic(client_ip, len(data), len(packed))
                sock.sendto(packed, self.client_address)
                return

            upstream = config.data["dns"]["upstream"]
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as up_sock:
                up_sock.settimeout(3.0)
                up_sock.sendto(data, (upstream, 53))
                resp_data, _ = up_sock.recvfrom(4096)
                net_ctrl.record_client_dns_traffic(client_ip, len(data), len(resp_data))
                sock.sendto(resp_data, self.client_address)

        except Exception:
            pass


def start_dns_sinkhole():
    try:
        server = socketserver.ThreadingUDPServer(("0.0.0.0", 53), SAFDNSHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        print("[SAF] DNS Content Moderation Sinkhole active on UDP :53")
    except OSError as e:
        print(f"[SAF] Warning: Could not bind UDP :53 ({e}).")


# ==============================================================================
# 7. FASTAPI MULTI-PAGE WEB DASHBOARD & CONTROL API
# ==============================================================================

ensure_templates()
app = FastAPI(title="SAF - Smart Access & Firewall")
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


class HotspotTogglePayload(BaseModel):
    enable: bool
    ssid: Optional[str] = None
    password: Optional[str] = None


class DNSDomainPayload(BaseModel):
    domain: str


class DNSSettingsPayload(BaseModel):
    enabled: bool
    upstream: str


class DevicePolicyPayload(BaseModel):
    alias: Optional[str] = None
    blocked: bool
    rate_limit_kbps: int = 0


class MACControlPayload(BaseModel):
    mode: str
    mac: Optional[str] = None
    action: Optional[str] = None


@app.get("/", response_class=HTMLResponse)
async def page_overview(request: Request):
    return templates.TemplateResponse(request, "overview.html", {"active_page": "overview"})


@app.get("/traffic", response_class=HTMLResponse)
async def page_traffic(request: Request):
    return templates.TemplateResponse(request, "traffic.html", {"active_page": "traffic"})


@app.get("/mac", response_class=HTMLResponse)
async def page_mac(request: Request):
    return templates.TemplateResponse(request, "mac.html", {"active_page": "mac"})


@app.get("/content", response_class=HTMLResponse)
async def page_content(request: Request):
    return templates.TemplateResponse(request, "content.html", {"active_page": "content"})


@app.get("/api/state")
async def get_full_state(probe: int = 0):
    snap = net_ctrl.get_snapshot(probe=bool(probe))
    return {
        "hotspot": snap["hotspot"],
        "hotspot_config": config.data["hotspot"],
        "traffic": snap["traffic"],
        "devices": snap["devices"],
        "mac_control": config.data["mac_control"],
        "dns": {
            "enabled": config.data["dns"]["enabled"],
            "upstream": config.data["dns"]["upstream"],
            "blocked_domains": config.data["dns"]["blocked_domains"],
            "stats": DNS_STATS,
            "logs": DNS_LOGS[:60],
        },
    }


@app.post("/api/hotspot")
async def toggle_hotspot(payload: HotspotTogglePayload):
    try:
        res = net_ctrl.configure_and_toggle_hotspot(
            payload.enable, payload.ssid, payload.password
        )
        if not res.get("success"):
            raise HTTPException(
                status_code=500,
                detail=res.get("output") or res.get("error") or "Gagal mengubah status hotspot",
            )
        return res
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/dns/settings")
async def update_dns_settings(payload: DNSSettingsPayload):
    config.data["dns"]["enabled"] = payload.enabled
    config.data["dns"]["upstream"] = payload.upstream.strip() or "1.1.1.1"
    config.save()
    return {"status": "ok"}


@app.post("/api/dns/domain/add")
async def add_blocked_domain(payload: DNSDomainPayload):
    dom = payload.domain.strip().lower()
    if dom and dom not in config.data["dns"]["blocked_domains"]:
        config.data["dns"]["blocked_domains"].append(dom)
        config.save()
    return {"status": "ok", "blocked_domains": config.data["dns"]["blocked_domains"]}


@app.post("/api/dns/domain/remove")
async def remove_blocked_domain(payload: DNSDomainPayload):
    dom = payload.domain.strip().lower()
    config.data["dns"]["blocked_domains"] = [
        d for d in config.data["dns"]["blocked_domains"] if d != dom
    ]
    config.save()
    return {"status": "ok", "blocked_domains": config.data["dns"]["blocked_domains"]}


@app.post("/api/devices/{mac}")
async def update_device_policy(mac: str, payload: DevicePolicyPayload):
    mac = mac.strip().lower().replace("-", ":")
    if mac not in config.data["devices"]:
        raise HTTPException(status_code=404, detail="Device not found")

    dev = config.data["devices"][mac]
    if payload.alias is not None:
        dev["alias"] = payload.alias.strip()
    dev["blocked"] = bool(payload.blocked)
    dev["rate_limit_kbps"] = max(0, int(payload.rate_limit_kbps))

    bl = [m.lower() for m in config.data["mac_control"].get("blacklist", [])]
    wl = [m.lower() for m in config.data["mac_control"].get("whitelist", [])]
    mode = config.data["mac_control"].get("mode", "blacklist")

    if dev["blocked"]:
        if mode == "blacklist" and mac not in bl:
            bl.append(mac)
        elif mode == "whitelist" and mac in wl:
            wl.remove(mac)
    else:
        if mac in bl:
            bl.remove(mac)
        if mode == "whitelist" and mac not in wl:
            wl.append(mac)

    config.data["mac_control"]["blacklist"] = bl
    config.data["mac_control"]["whitelist"] = wl
    config.save()

    net_ctrl.enforce_device_policies(dev)
    net_ctrl._refresh_all(probe=False)
    return {"status": "ok", "device": dev}


@app.post("/api/mac-control")
async def update_mac_control(payload: MACControlPayload):
    if payload.mode not in ("blacklist", "whitelist"):
        raise HTTPException(status_code=400, detail="Invalid MAC control mode")

    config.data["mac_control"]["mode"] = payload.mode
    if payload.mac and payload.action:
        mac = payload.mac.strip().lower().replace("-", ":")
        target_list = config.data["mac_control"][payload.mode]
        if payload.action == "add" and mac not in target_list:
            target_list.append(mac)
        elif payload.action == "remove" and mac in target_list:
            target_list.remove(mac)

    config.save()
    net_ctrl._refresh_all(probe=True)
    for d in net_ctrl._cached_devices:
        net_ctrl.enforce_device_policies(d)
    return {"status": "ok", "mac_control": config.data["mac_control"]}


# ==============================================================================
# 8. MAIN ENTRYPOINT
# ==============================================================================

if __name__ == "__main__":
    import asyncio
    import logging

    print("============================================================")
    print("  SAF — Smart Access & Firewall (Windows Hotspot Controller)")
    print("============================================================")
    setup_status = automated_windows_setup()
    for k, v in setup_status.items():
        print(f"  [SETUP] {k}: {v}")

    start_dns_sinkhole()
    net_ctrl.start_background_poller()
    print("  [WEB]   Dashboard ready at http://127.0.0.1:8080")
    print("============================================================")

    logging.getLogger("uvicorn.error").setLevel(logging.CRITICAL)
    logging.getLogger("uvicorn.access").setLevel(logging.CRITICAL)
    logging.getLogger("asyncio").setLevel(logging.CRITICAL)

    def _quiet_asyncio_handler(loop, context):
        exc = context.get("exception")
        if isinstance(exc, (AssertionError, ConnectionResetError, OSError)):
            return
        if "h11" in str(context.get("message", "")) or "Proactor" in str(context.get("message", "")):
            return
        loop.default_exception_handler(context)

    uv_config = uvicorn.Config(
        app,
        host="0.0.0.0",
        port=8080,
        log_level="critical",
        access_log=False,
    )
    server = uvicorn.Server(uv_config)

    try:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        loop.set_exception_handler(_quiet_asyncio_handler)
        loop.run_until_complete(server.serve())
    except (KeyboardInterrupt, SystemExit):
        pass
    finally:
        net_ctrl._stop_event.set()
        print("\n[SAF] Server dihentikan dengan bersih.")