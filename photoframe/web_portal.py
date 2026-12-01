"""
Password-protected Local Web Control Portal (HTTPS Server + 6-language UI).
Supports English (en), Chinese (zh), Japanese (ja), Korean (ko), Spanish (es), and German (de).
"""

import http.cookies
import http.server
import json
import os
import socket
import socketserver
import ssl
import tempfile
import threading
import time
import urllib.parse
from typing import TYPE_CHECKING, Any, Dict, Optional, Type

from .config import FrameConfigStore
from .fleet import FleetManager, is_vpn_or_localhost_ip, verify_peer_password_auth, verify_peer_request
from .hardware import logger
from .m3_assets import get_m3_asset
from .mdns import MDNS_HOSTNAME, get_active_mdns_hostname, start_mdns_responder

if TYPE_CHECKING:
    from .app import SlideshowApp

SUPPORTED_LANGUAGES = ("en", "zh", "ja", "ko", "es", "de")

WEB_PORTAL_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>Photo Frame Control Portal</title>
<script>
(function() {
  var theme = 'dark';
  try {
    var saved = localStorage.getItem('frame_theme');
    if (saved === 'light' || saved === 'dark') {
      theme = saved;
    } else if (window.matchMedia && window.matchMedia('(prefers-color-scheme: light)').matches) {
      theme = 'light';
    }
  } catch (e) {}
  document.documentElement.setAttribute('data-theme', theme);
})();
</script>
<script type="module" src="/assets/m3/index.js"></script>
<style>
  :root, :root[data-theme="dark"] {
    color-scheme: dark;
    --md-sys-color-surface: #121214;
    --md-sys-color-surface-container-low: #242428;
    --md-sys-color-surface-container: #1C1C1E;
    --md-sys-color-surface-container-high: #2A2A2F;
    --md-sys-color-surface-container-highest: #323238;
    --md-sys-color-on-surface: #F2F2F7;
    --md-sys-color-on-surface-variant: #AEAEB6;
    --md-sys-color-primary: #1B65C6;
    --md-sys-color-on-primary: #FFFFFF;
    --md-sys-color-primary-container: #1E3452;
    --md-sys-color-on-primary-container: #D6E6FF;
    --md-sys-color-accent-text: #7AB0F5;
    --md-sys-color-secondary: #B0B5BD;
    --md-sys-color-secondary-container: #2E3136;
    --md-sys-color-on-secondary-container: #E5E7EB;
    --md-sys-color-outline: #6E6E78;
    --md-sys-color-outline-variant: #38383F;
    --md-sys-color-card-border: #38383F;
    --md-sys-color-subtle-border: #414149;
    --md-sys-color-control-border: #54545E;
    --md-sys-color-hover-outline: #70707C;
    --md-sys-color-outlined-border: #526070;
    --md-sys-color-tonal-border: #4B5058;
    --md-sys-color-error: #E07A76;
    --md-sys-color-on-error: #FFFFFF;
    --md-sys-color-error-container: #2E1E20;
    --md-sys-color-on-error-container: #E2A3A0;
    --md-sys-color-danger-border: #63393C;
    --md-sys-color-success: #52B788;
    --md-sys-color-success-container: #1D2B22;
    --md-sys-color-on-success-container: #9BD0AF;
    --md-sys-color-success-border: #3B5C47;
    --md-sys-color-warn-container: #2B251C;
    --md-sys-color-on-warn-container: #D8BF92;
    --md-sys-color-warn-border: #5C4B32;
    --md-sys-color-shadow: #000000;
    --md-sys-color-neutral-btn-bg: #2A2A2E;
    --md-sys-color-neutral-btn-hover: #343439;
    --md-sys-color-neutral-btn-active: #3D3D44;
    --md-sys-color-primary-hover: #2270D6;
    --md-sys-color-primary-active: #1656AA;
    --md-sys-color-tonal-hover: #383C42;
    --md-sys-color-tonal-active: #41464E;
    --md-sys-color-outlined-hover: rgba(122, 176, 245, 0.10);
    --md-sys-color-outlined-active: rgba(122, 176, 245, 0.16);
    --md-sys-color-success-hover: #25372C;
    --md-sys-color-warn-hover: #362E23;
    --md-sys-color-danger-hover: #3A2528;
    --md-sys-color-subtle-hover: rgba(242, 242, 247, 0.05);
    --md-switch-track-color: #2C2C32;
    --md-switch-hover-track-color: #34343B;
    --md-switch-handle-color: #B8B8C2;
    --md-switch-hover-handle-color: #D1D1DA;
    --md-switch-icon-color: #1C1C1E;
    --md-switch-hover-icon-color: #1C1C1E;
    --md-switch-selected-handle-color: #FFFFFF;
    --md-switch-selected-hover-handle-color: #F2F2F7;
    --md-switch-selected-focus-handle-color: #FFFFFF;
    --md-switch-selected-pressed-handle-color: #E5E7EB;
    --md-switch-selected-icon-color: #1B65C6;
    --md-switch-selected-hover-icon-color: #1B65C6;
    --md-switch-selected-focus-icon-color: #1B65C6;
    --md-switch-selected-pressed-icon-color: #1B65C6;
    --md-switch-hover-state-layer-opacity: 0.06;
    --md-switch-selected-hover-state-layer-opacity: 0.06;
    --card-shadow: 0 2px 10px rgba(0, 0, 0, 0.28);
    --focus-ring-halo: rgba(122, 176, 245, 0.22);
    --bg: var(--md-sys-color-surface);
    --card: var(--md-sys-color-surface-container);
    --card-border: var(--md-sys-color-card-border);
    --text: var(--md-sys-color-on-surface);
    --muted: var(--md-sys-color-on-surface-variant);
    --accent: var(--md-sys-color-accent-text);
    --input-bg: var(--md-sys-color-surface-container-low);
    --nav-bg: rgba(28, 28, 30, 0.94);
    --backdrop-bg: rgba(0, 0, 0, 0.68);
  }
  :root[data-theme="light"] {
    color-scheme: light;
    --md-sys-color-surface: #F2F2F7;
    --md-sys-color-surface-container-low: #F6F6FA;
    --md-sys-color-surface-container: #FFFFFF;
    --md-sys-color-surface-container-high: #EAEAEF;
    --md-sys-color-surface-container-highest: #DEDEE6;
    --md-sys-color-on-surface: #1D1D1F;
    --md-sys-color-on-surface-variant: #515158;
    --md-sys-color-primary: #0066CC;
    --md-sys-color-on-primary: #FFFFFF;
    --md-sys-color-primary-container: #D9EAFF;
    --md-sys-color-on-primary-container: #002B5C;
    --md-sys-color-accent-text: #0066CC;
    --md-sys-color-secondary: #4F606F;
    --md-sys-color-secondary-container: #E8ECF2;
    --md-sys-color-on-secondary-container: #1D242B;
    --md-sys-color-outline: #74747E;
    --md-sys-color-outline-variant: #BDBDC7;
    --md-sys-color-card-border: #BDBDC7;
    --md-sys-color-subtle-border: #AEAEB8;
    --md-sys-color-control-border: #8A8A94;
    --md-sys-color-hover-outline: #5E5E68;
    --md-sys-color-outlined-border: #6E8299;
    --md-sys-color-tonal-border: #A0AAB8;
    --md-sys-color-error: #C62828;
    --md-sys-color-on-error: #FFFFFF;
    --md-sys-color-error-container: #FDF0EF;
    --md-sys-color-on-error-container: #A61E18;
    --md-sys-color-danger-border: #D98782;
    --md-sys-color-success: #18794E;
    --md-sys-color-success-container: #EAF5EE;
    --md-sys-color-on-success-container: #155E34;
    --md-sys-color-success-border: #76B58E;
    --md-sys-color-warn-container: #FCF4E4;
    --md-sys-color-on-warn-container: #7A4806;
    --md-sys-color-warn-border: #C99B49;
    --md-sys-color-shadow: #000000;
    --md-sys-color-neutral-btn-bg: #F2F2F7;
    --md-sys-color-neutral-btn-hover: #E5E5EC;
    --md-sys-color-neutral-btn-active: #D8D8E2;
    --md-sys-color-primary-hover: #0055B3;
    --md-sys-color-primary-active: #004799;
    --md-sys-color-tonal-hover: #DCE2EC;
    --md-sys-color-tonal-active: #CFD7E4;
    --md-sys-color-outlined-hover: rgba(0, 102, 204, 0.07);
    --md-sys-color-outlined-active: rgba(0, 102, 204, 0.13);
    --md-sys-color-success-hover: #DCEEE2;
    --md-sys-color-warn-hover: #F6E8CC;
    --md-sys-color-danger-hover: #F9DFDD;
    --md-sys-color-subtle-hover: rgba(23, 28, 34, 0.05);
    --md-switch-track-color: #E2E2E8;
    --md-switch-hover-track-color: #D6D6DE;
    --md-switch-handle-color: #63636B;
    --md-switch-hover-handle-color: #48484F;
    --md-switch-icon-color: #FFFFFF;
    --md-switch-hover-icon-color: #FFFFFF;
    --md-switch-selected-handle-color: #FFFFFF;
    --md-switch-selected-hover-handle-color: #F2F2F7;
    --md-switch-selected-focus-handle-color: #FFFFFF;
    --md-switch-selected-pressed-handle-color: #E5E7EB;
    --md-switch-selected-icon-color: #0055B3;
    --md-switch-selected-hover-icon-color: #0055B3;
    --md-switch-selected-focus-icon-color: #0055B3;
    --md-switch-selected-pressed-icon-color: #0055B3;
    --md-switch-hover-state-layer-opacity: 0.06;
    --md-switch-selected-hover-state-layer-opacity: 0.06;
    --card-shadow: 0 1px 3px rgba(0, 0, 0, 0.06), 0 4px 12px rgba(0, 0, 0, 0.03);
    --focus-ring-halo: rgba(0, 102, 204, 0.18);
    --bg: var(--md-sys-color-surface);
    --card: var(--md-sys-color-surface-container);
    --card-border: var(--md-sys-color-card-border);
    --text: var(--md-sys-color-on-surface);
    --muted: var(--md-sys-color-on-surface-variant);
    --accent: var(--md-sys-color-accent-text);
    --input-bg: var(--md-sys-color-surface-container-low);
    --nav-bg: rgba(255, 255, 255, 0.95);
    --backdrop-bg: rgba(15, 23, 42, 0.45);
  }
  * { box-sizing: border-box; margin: 0; padding: 0; }
  html { -webkit-text-size-adjust: 100%; overflow-x: hidden; overflow-x: clip; }
  body {
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
    background: var(--md-sys-color-surface);
    color: var(--md-sys-color-on-surface);
    line-height: 1.5;
    padding: 16px 14px 48px;
    overflow-x: hidden; overflow-x: clip;
    transition: background-color 0.18s ease, color 0.18s ease;
    -webkit-font-smoothing: antialiased;
  }
  .skip-link {
    position: absolute; left: -9999px; top: 8px; z-index: 10000;
    background: var(--md-sys-color-primary); color: var(--md-sys-color-on-primary);
    padding: 12px 18px; border-radius: 999px; font-weight: 600; font-size: 0.9rem;
    text-decoration: none;
  }
  .skip-link:focus { left: 16px; outline: 3px solid var(--md-sys-color-on-surface); outline-offset: 2px; }
  :focus-visible {
    outline: 2.5px solid var(--md-sys-color-accent-text);
    outline-offset: 2px;
  }
  .m3-icon { width: 19px; height: 19px; flex-shrink: 0; display: inline-block; }
  .m3-icon-brand { width: 24px; height: 24px; color: var(--md-sys-color-accent-text); }
  .m3-icon-sm { width: 15px; height: 15px; flex-shrink: 0; color: var(--md-sys-color-on-surface-variant); }
  .container { max-width: 820px; width: 100%; min-width: 0; margin: 0 auto; }
  .top-app-bar {
    display: flex; align-items: center; justify-content: space-between;
    flex-wrap: wrap; gap: 12px; margin-bottom: 16px;
    padding: 8px 4px 14px;
    border-bottom: 1.5px solid var(--md-sys-color-card-border);
  }
  .brand-cluster { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; min-width: 0; }
  .brand-cluster h1 {
    font-size: 1.25rem; font-weight: 700; letter-spacing: -0.015em;
    color: var(--md-sys-color-on-surface);
  }
  .header-actions {
    display: flex; align-items: center; gap: 8px; flex-wrap: wrap;
  }
  .theme-switch-wrap {
    display: inline-flex; align-items: center; gap: 8px;
    min-height: 48px; padding: 4px 8px; border-radius: 999px;
    cursor: pointer; user-select: none;
  }
  md-switch {
    --md-switch-track-height: 32px;
    --md-switch-track-width: 52px;
  }
  md-switch:not(:defined) {
    position: relative; display: inline-flex; align-items: center;
    width: 52px; height: 32px; border-radius: 999px; flex-shrink: 0;
    background: var(--md-switch-track-color);
    border: 2px solid var(--md-sys-color-outline);
    cursor: pointer; transition: background-color 0.16s ease, border-color 0.16s ease;
  }
  md-switch:not(:defined)::after {
    content: ""; position: absolute; left: 5px; width: 18px; height: 18px;
    border-radius: 50%; background: var(--md-switch-handle-color);
    transition: transform 0.16s ease, background-color 0.16s ease;
  }
  md-switch:not(:defined)[aria-checked="true"],
  md-switch:not(:defined)[selected] {
    background: var(--md-sys-color-primary);
    border-color: var(--md-sys-color-primary);
  }
  md-switch:not(:defined)[aria-checked="true"]::after,
  md-switch:not(:defined)[selected]::after {
    transform: translateX(20px); width: 22px; height: 22px; left: 3px;
    background: #FFFFFF;
  }
  md-switch [slot="on-icon"], md-switch [slot="off-icon"] { width: 16px; height: 16px; }
  md-switch:not(:defined) [slot] { display: none; }

  /* Desktop Material 3 Top Tabs */
  .desktop-tabs-wrap {
    margin-bottom: 18px;
    border-bottom: 1.5px solid var(--md-sys-color-card-border);
  }
  md-tabs {
    --md-primary-tab-container-color: transparent;
    --md-primary-tab-active-indicator-color: var(--md-sys-color-accent-text);
    --md-primary-tab-active-label-text-color: var(--md-sys-color-accent-text);
    --md-primary-tab-active-hover-label-text-color: var(--md-sys-color-accent-text);
    --md-primary-tab-active-focus-label-text-color: var(--md-sys-color-accent-text);
    --md-primary-tab-inactive-label-text-color: var(--md-sys-color-on-surface-variant);
    --md-primary-tab-inactive-hover-label-text-color: var(--md-sys-color-on-surface);
    --md-primary-tab-active-icon-color: var(--md-sys-color-accent-text);
    --md-primary-tab-inactive-icon-color: var(--md-sys-color-on-surface-variant);
    --md-primary-tab-hover-state-layer-color: var(--md-sys-color-on-surface);
    --md-primary-tab-hover-state-layer-opacity: 0.06;
    --md-primary-tab-active-hover-state-layer-color: var(--md-sys-color-accent-text);
    --md-primary-tab-active-hover-state-layer-opacity: 0.06;
    width: 100%;
  }
  md-tabs:not(:defined) {
    display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 4px;
  }
  md-primary-tab:not(:defined) {
    display: inline-flex; align-items: center; justify-content: center; gap: 8px;
    min-height: 48px; padding: 10px 14px; cursor: pointer;
    font-size: 0.9rem; font-weight: 600; color: var(--md-sys-color-on-surface-variant);
    border-bottom: 3px solid transparent; user-select: none;
  }
  md-primary-tab:not(:defined)[active] {
    color: var(--md-sys-color-accent-text);
    border-bottom-color: var(--md-sys-color-accent-text);
  }
  .tab-inline-icon { width: 18px; height: 18px; display: inline-flex; align-items: center; }

  /* Mobile Material 3 Bottom Navigation Bar */
  .m3-nav-bar { display: none; }

  /* Cards & Surfaces */
  .m3-card {
    background: var(--md-sys-color-surface-container);
    border: 1.5px solid var(--md-sys-color-card-border);
    box-shadow: var(--card-shadow);
    border-radius: 20px; padding: 20px; margin-bottom: 16px;
    min-width: 0; max-width: 100%;
  }
  .card-header {
    display: flex; align-items: center; justify-content: space-between;
    flex-wrap: wrap; gap: 10px; margin-bottom: 16px;
  }
  .m3-card h2 {
    font-size: 1.05rem; font-weight: 600; color: var(--md-sys-color-on-surface);
    display: flex; align-items: center; gap: 8px; letter-spacing: -0.01em;
  }
  .card-sub-desc {
    font-size: 0.86rem; color: var(--md-sys-color-on-surface-variant);
    margin-bottom: 14px; line-height: 1.5;
  }

  /* Status Badges */
  .badge {
    display: inline-flex; align-items: center; gap: 6px;
    padding: 5px 12px; border-radius: 999px; font-size: 0.78rem; font-weight: 600;
    min-width: 0; max-width: 100%;
    background: var(--md-sys-color-surface-container-high);
    color: var(--md-sys-color-on-surface-variant);
    border: 1.5px solid var(--md-sys-color-subtle-border);
  }
  .status-dot {
    width: 8px; height: 8px; border-radius: 50%; background: currentColor; flex-shrink: 0;
  }
  .badge.active {
    background: var(--md-sys-color-success-container);
    color: var(--md-sys-color-on-success-container);
    border-color: var(--md-sys-color-success-border);
  }
  .badge.night {
    background: var(--md-sys-color-warn-container);
    color: var(--md-sys-color-on-warn-container);
    border-color: var(--md-sys-color-warn-border);
  }
  .badge.offline {
    background: var(--md-sys-color-error-container);
    color: var(--md-sys-color-on-error-container);
    border-color: var(--md-sys-color-danger-border);
  }
  .badge.host-badge {
    background: var(--md-sys-color-secondary-container);
    color: var(--md-sys-color-on-secondary-container);
    border-color: var(--md-sys-color-tonal-border);
  }
  .badge.ver-badge {
    background: var(--md-sys-color-surface-container-high);
    color: var(--md-sys-color-on-surface-variant);
  }
  #active-album-title-badge { max-width: 100%; min-width: 0; overflow: hidden; }
  .active-badge-inner {
    display: inline-flex; align-items: center; gap: 5px;
    min-width: 0; max-width: 100%;
  }
  .active-badge-text {
    min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  }

  /* M3 Buttons (custom properties prevent :hover specificity collisions) */
  button, .m3-btn {
    --btn-bg: var(--md-sys-color-neutral-btn-bg);
    --btn-fg: var(--md-sys-color-on-surface);
    --btn-border: var(--md-sys-color-control-border);
    --btn-hover-bg: var(--md-sys-color-neutral-btn-hover);
    --btn-hover-fg: var(--btn-fg);
    --btn-hover-border: var(--md-sys-color-hover-outline);
    --btn-active-bg: var(--md-sys-color-neutral-btn-active);
    appearance: none; font-family: inherit;
    border: 1.5px solid var(--btn-border);
    background: var(--btn-bg);
    color: var(--btn-fg);
    font-weight: 600; font-size: 0.88rem;
    min-height: 44px; padding: 10px 18px; border-radius: 999px;
    cursor: pointer; transition: background-color 0.15s ease, border-color 0.15s ease, color 0.15s ease;
    display: inline-flex; align-items: center; justify-content: center; gap: 8px;
    max-width: 100%; text-decoration: none;
  }
  button .m3-icon-sm, .m3-btn .m3-icon-sm { color: currentColor; }
  button:hover:not(:disabled), .m3-btn:hover:not(:disabled) {
    background: var(--btn-hover-bg);
    color: var(--btn-hover-fg);
    border-color: var(--btn-hover-border);
  }
  button:active:not(:disabled), .m3-btn:active:not(:disabled) {
    background: var(--btn-active-bg);
  }
  button:disabled { opacity: 0.55; cursor: not-allowed; }
  button.primary, .m3-btn.primary {
    --btn-bg: var(--md-sys-color-primary);
    --btn-fg: var(--md-sys-color-on-primary);
    --btn-border: var(--md-sys-color-primary);
    --btn-hover-bg: var(--md-sys-color-primary-hover);
    --btn-hover-fg: var(--md-sys-color-on-primary);
    --btn-hover-border: var(--md-sys-color-primary-hover);
    --btn-active-bg: var(--md-sys-color-primary-active);
  }
  button.tonal, .m3-btn.tonal {
    --btn-bg: var(--md-sys-color-secondary-container);
    --btn-fg: var(--md-sys-color-on-secondary-container);
    --btn-border: var(--md-sys-color-tonal-border);
    --btn-hover-bg: var(--md-sys-color-tonal-hover);
    --btn-hover-fg: var(--md-sys-color-on-secondary-container);
    --btn-hover-border: var(--md-sys-color-hover-outline);
    --btn-active-bg: var(--md-sys-color-tonal-active);
  }
  button.outlined, .m3-btn.outlined {
    --btn-bg: transparent;
    --btn-fg: var(--md-sys-color-accent-text);
    --btn-border: var(--md-sys-color-outlined-border);
    --btn-hover-bg: var(--md-sys-color-outlined-hover);
    --btn-hover-fg: var(--md-sys-color-accent-text);
    --btn-hover-border: var(--md-sys-color-accent-text);
    --btn-active-bg: var(--md-sys-color-outlined-active);
  }
  button.success {
    --btn-bg: var(--md-sys-color-success-container);
    --btn-fg: var(--md-sys-color-on-success-container);
    --btn-border: var(--md-sys-color-success-border);
    --btn-hover-bg: var(--md-sys-color-success-hover);
    --btn-hover-fg: var(--md-sys-color-on-success-container);
    --btn-hover-border: var(--md-sys-color-success-border);
    --btn-active-bg: var(--md-sys-color-success-hover);
  }
  button.warn {
    --btn-bg: var(--md-sys-color-warn-container);
    --btn-fg: var(--md-sys-color-on-warn-container);
    --btn-border: var(--md-sys-color-warn-border);
    --btn-hover-bg: var(--md-sys-color-warn-hover);
    --btn-hover-fg: var(--md-sys-color-on-warn-container);
    --btn-hover-border: var(--md-sys-color-warn-border);
    --btn-active-bg: var(--md-sys-color-warn-hover);
  }
  button.danger {
    --btn-bg: var(--md-sys-color-error-container);
    --btn-fg: var(--md-sys-color-on-error-container);
    --btn-border: var(--md-sys-color-danger-border);
    --btn-hover-bg: var(--md-sys-color-danger-hover);
    --btn-hover-fg: var(--md-sys-color-on-error-container);
    --btn-hover-border: var(--md-sys-color-danger-border);
    --btn-active-bg: var(--md-sys-color-danger-hover);
  }
  button.btn-sm { min-height: 40px; padding: 6px 14px; font-size: 0.82rem; }
  button.m3-chip, .m3-chip {
    --btn-bg: var(--md-sys-color-surface-container-low);
    --btn-fg: var(--md-sys-color-on-surface);
    --btn-border: var(--md-sys-color-control-border);
    --btn-hover-bg: var(--md-sys-color-neutral-btn-bg);
    --btn-hover-fg: var(--md-sys-color-on-surface);
    --btn-hover-border: var(--md-sys-color-hover-outline);
    --btn-active-bg: var(--md-sys-color-neutral-btn-hover);
    min-height: 40px; padding: 6px 14px; border-radius: 10px;
    font-size: 0.82rem; gap: 6px;
  }
  button.m3-chip[aria-expanded="true"], .m3-chip[aria-expanded="true"] {
    --btn-bg: var(--md-sys-color-secondary-container);
    --btn-fg: var(--md-sys-color-on-secondary-container);
    --btn-border: var(--md-sys-color-tonal-border);
    --btn-hover-bg: var(--md-sys-color-tonal-hover);
    --btn-hover-fg: var(--md-sys-color-on-secondary-container);
    --btn-hover-border: var(--md-sys-color-hover-outline);
    --btn-active-bg: var(--md-sys-color-tonal-active);
  }

  /* Stats & Transport Grids */
  .stats-grid {
    display: grid; grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 10px; margin-bottom: 16px;
  }
  .stat-box {
    background: var(--md-sys-color-surface-container-low);
    border-radius: 14px; padding: 12px 14px;
    border: 1.5px solid var(--md-sys-color-subtle-border);
    min-width: 0;
  }
  .stat-label {
    font-size: 0.72rem; font-weight: 600; color: var(--md-sys-color-on-surface-variant);
    text-transform: uppercase; letter-spacing: 0.04em;
  }
  .stat-val {
    font-size: 0.92rem; font-weight: 600; margin-top: 3px;
    color: var(--md-sys-color-on-surface);
    word-break: break-word;
  }
  .transport-row {
    display: grid; grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 10px; margin-bottom: 10px;
  }
  .btn-grid {
    display: grid; grid-template-columns: repeat(auto-fit, minmax(min(150px, 100%), 1fr));
    gap: 10px;
  }
  .recent-stream-box {
    margin-top: 12px; padding-top: 12px;
    border-top: 1.5px solid var(--md-sys-color-subtle-border);
  }
  .recent-stream-title {
    font-size: 0.78rem; font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em;
    color: var(--md-sys-color-on-surface-variant); margin-bottom: 8px;
    display: flex; align-items: center; gap: 6px;
  }
  .recent-btn-row {
    display: grid; grid-template-columns: repeat(auto-fit, minmax(min(150px, 100%), 1fr));
    gap: 10px;
  }
  .recent-banner {
    display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap;
    margin-bottom: 10px; padding: 10px 14px; border-radius: 14px;
    background: var(--md-sys-color-secondary-container);
    color: var(--md-sys-color-on-secondary-container);
    border: 1.5px solid var(--md-sys-color-accent-text);
    font-size: 0.86rem; font-weight: 700;
  }
  .recent-banner-left {
    display: inline-flex; align-items: center; gap: 8px; min-width: 0; max-width: 100%;
  }
  #recent-stream-text { min-width: 0; overflow-wrap: anywhere; }

  /* Photo Creation Timeline Heat Map */
  .heatmap-summary-grid {
    display: grid; grid-template-columns: repeat(auto-fit, minmax(min(150px, 100%), 1fr));
    gap: 10px; margin-bottom: 14px;
  }
  .heatmap-legend-row {
    display: flex; align-items: center; justify-content: space-between;
    gap: 12px; flex-wrap: wrap; margin-bottom: 10px;
    font-size: 0.78rem; color: var(--md-sys-color-on-surface-variant);
  }
  .heatmap-legend-items {
    display: inline-flex; align-items: center; gap: 14px; flex-wrap: wrap;
  }
  .heatmap-legend-item {
    display: inline-flex; align-items: center; gap: 6px; font-weight: 600;
  }
  .heatmap-swatch {
    width: 12px; height: 12px; border-radius: 3px; display: inline-block;
  }
  .heatmap-swatch.lib {
    background: rgba(124, 154, 255, 0.25);
    border: 1.5px solid rgba(124, 154, 255, 0.55);
  }
  .heatmap-swatch.shown-1 { background: #38BDF8; }
  .heatmap-swatch.shown-2 { background: #F59E0B; }
  .heatmap-swatch.shown-3 { background: #F97316; }
  .heatmap-swatch.shown-4 { background: #EF4444; }
  .heatmap-spectrum-wrap {
    background: var(--md-sys-color-surface-container-low);
    border: 1.5px solid var(--md-sys-color-subtle-border);
    border-radius: 14px; padding: 14px 14px 10px;
    overflow-x: auto;
  }
  .heatmap-bars-track {
    display: flex; align-items: flex-end; gap: 3px;
    height: 118px; min-width: 100%; width: max-content;
    padding-bottom: 4px; border-bottom: 1.5px solid var(--md-sys-color-subtle-border);
  }
  .heatmap-bar-col {
    flex: 1 0 7px; max-width: 28px; height: 100%;
    display: flex; flex-direction: column; justify-content: flex-end;
    position: relative; cursor: pointer; border-radius: 4px 4px 0 0;
  }
  .heatmap-bar-col:hover, .heatmap-bar-col:focus-visible {
    background: rgba(124, 154, 255, 0.10);
    outline: none;
  }
  .heatmap-bar-lib {
    width: 100%; border-radius: 3px 3px 0 0;
    background: rgba(124, 154, 255, 0.22);
    border-top: 1.5px solid rgba(124, 154, 255, 0.50);
    position: relative; overflow: hidden;
    display: flex; flex-direction: column; justify-content: flex-end;
    transition: height 0.2s ease;
  }
  .heatmap-bar-col.empty-bucket .heatmap-bar-lib {
    background: transparent; border-top: 1px dashed rgba(148, 163, 184, 0.22);
  }
  .heatmap-bar-shown {
    width: 100%; border-radius: 2px 2px 0 0;
    transition: height 0.2s ease, background-color 0.2s ease;
  }
  .heatmap-heat-0 { background: transparent; }
  .heatmap-heat-1 { background: linear-gradient(180deg, #38BDF8, #0284C7); }
  .heatmap-heat-2 { background: linear-gradient(180deg, #FBBF24, #D97706); }
  .heatmap-heat-3 { background: linear-gradient(180deg, #FB923C, #EA580C); }
  .heatmap-heat-4 { background: linear-gradient(180deg, #F87171, #DC2626); }
  .heatmap-axis-row {
    display: flex; justify-content: space-between; align-items: center;
    margin-top: 6px; font-size: 0.74rem; font-weight: 600;
    color: var(--md-sys-color-on-surface-variant);
  }
  .heatmap-Matrix-title {
    font-size: 0.76rem; font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em;
    color: var(--md-sys-color-on-surface-variant); margin: 12px 0 8px;
  }
  .heatmap-matrix-wrap {
    overflow-x: auto;
    background: var(--md-sys-color-surface-container-low);
    border: 1.5px solid var(--md-sys-color-subtle-border);
    border-radius: 14px; padding: 10px 12px;
  }
  .heatmap-matrix-table {
    width: 100%; border-collapse: separate; border-spacing: 4px;
    font-size: 0.74rem; min-width: 420px;
  }
  .heatmap-matrix-table th {
    text-align: center; font-weight: 700; color: var(--md-sys-color-on-surface-variant);
    padding: 2px 4px;
  }
  .heatmap-matrix-table th.yr-col {
    text-align: left; width: 48px;
  }
  .heatmap-cell {
    height: 22px; border-radius: 5px; text-align: center; vertical-align: middle;
    font-size: 0.68rem; font-weight: 700; cursor: pointer;
    border: 1px solid rgba(148, 163, 184, 0.16);
    transition: transform 0.12s ease, border-color 0.12s ease;
  }
  .heatmap-cell:hover, .heatmap-cell:focus-visible {
    transform: scale(1.08);
    border-color: var(--md-sys-color-accent-text);
    outline: none;
  }
  .heatmap-cell.cell-none {
    background: rgba(148, 163, 184, 0.06); color: transparent; border-color: transparent;
  }
  .heatmap-cell.cell-unshown {
    background: rgba(124, 154, 255, 0.16);
    border-color: rgba(124, 154, 255, 0.35);
    color: var(--md-sys-color-on-surface-variant);
  }
  .heatmap-cell.cell-h1 { background: rgba(56, 189, 248, 0.32); border-color: #38BDF8; color: var(--md-sys-color-on-surface); }
  .heatmap-cell.cell-h2 { background: rgba(245, 158, 11, 0.38); border-color: #F59E0B; color: var(--md-sys-color-on-surface); }
  .heatmap-cell.cell-h3 { background: rgba(249, 115, 22, 0.48); border-color: #F97316; color: #FFFFFF; }
  .heatmap-cell.cell-h4 { background: rgba(239, 68, 68, 0.62); border-color: #EF4444; color: #FFFFFF; }
  .heatmap-detail-pill {
    margin-top: 10px; padding: 9px 13px; border-radius: 12px;
    background: var(--md-sys-color-surface-container-high);
    border: 1.5px solid var(--md-sys-color-subtle-border);
    font-size: 0.82rem; font-weight: 600;
    color: var(--md-sys-color-on-surface);
    display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap;
  }

  /* Forms & Outlined Inputs */
  .form-grid {
    display: grid; grid-template-columns: repeat(auto-fit, minmax(min(230px, 100%), 1fr));
    gap: 14px;
  }
  .form-group { display: flex; flex-direction: column; gap: 6px; min-width: 0; }
  .form-group.full { grid-column: 1 / -1; }
  label {
    font-size: 0.84rem; font-weight: 600; color: var(--md-sys-color-on-surface-variant);
  }
  input[type="text"], input[type="password"], input[type="number"], input[type="time"], select {
    width: 100%; min-height: 46px; padding: 10px 14px; border-radius: 12px;
    border: 1.5px solid var(--md-sys-color-control-border);
    background: var(--md-sys-color-surface-container-low);
    color: var(--md-sys-color-on-surface);
    font-size: 0.94rem; font-family: inherit;
    transition: border-color 0.15s ease, background-color 0.15s ease, box-shadow 0.15s ease;
  }
  input:hover:not(:focus):not(:disabled), select:hover:not(:focus):not(:disabled) {
    border-color: var(--md-sys-color-hover-outline);
  }
  input:focus, select:focus {
    outline: none;
    border-color: var(--md-sys-color-accent-text);
    box-shadow: 0 0 0 3px var(--focus-ring-halo);
  }
  .switch-field-row {
    display: flex; align-items: center; justify-content: space-between; gap: 14px;
    min-height: 52px; padding: 10px 14px; border-radius: 14px;
    background: var(--md-sys-color-surface-container-low);
    border: 1.5px solid var(--md-sys-color-subtle-border);
  }
  .switch-field-row label {
    color: var(--md-sys-color-on-surface); font-size: 0.9rem; font-weight: 600;
    cursor: pointer; flex: 1; min-width: 0; overflow-wrap: anywhere;
  }
  .m3-toggle {
    appearance: none; -webkit-appearance: none; position: relative;
    width: 52px; height: 32px; border-radius: 999px; flex-shrink: 0;
    background: var(--md-switch-track-color);
    border: 2px solid var(--md-sys-color-outline);
    cursor: pointer; transition: background-color 0.16s ease, border-color 0.16s ease;
  }
  .m3-toggle::after {
    content: ""; position: absolute; top: 5px; left: 5px;
    width: 18px; height: 18px; border-radius: 50%;
    background: var(--md-switch-handle-color);
    transition: transform 0.16s ease, background-color 0.16s ease, width 0.16s ease, height 0.16s ease;
  }
  .m3-toggle:checked {
    background: var(--md-sys-color-primary);
    border-color: var(--md-sys-color-primary);
  }
  .m3-toggle:checked::after {
    top: 3px; left: 3px; width: 22px; height: 22px;
    transform: translateX(20px);
    background: #FFFFFF;
  }
  .char-anim-chips {
    display: flex; flex-wrap: wrap; gap: 8px;
    max-width: 100%; min-width: 0;
  }
  .char-anim-chip {
    display: inline-flex; align-items: center; gap: 6px;
    max-width: 100%; min-width: 0; overflow: hidden;
    text-overflow: ellipsis; white-space: nowrap;
    padding: 8px 14px; border-radius: 999px;
    min-height: 38px; width: auto;
    font-size: 0.85rem; font-weight: 600;
    background: var(--md-sys-color-surface-container-low);
    color: var(--md-sys-color-on-surface-variant);
    border: 1.5px solid var(--md-sys-color-subtle-border);
    cursor: pointer; transition: background-color 0.14s ease, border-color 0.14s ease, color 0.14s ease;
  }
  .char-anim-chip.active {
    background: var(--md-sys-color-primary-container);
    color: var(--md-sys-color-on-primary-container);
    border-color: var(--md-sys-color-primary);
  }
  .char-anim-chip-dot {
    width: 10px; height: 10px; border-radius: 50%; flex-shrink: 0;
    background: var(--md-sys-color-outline);
  }
  .char-anim-chip.active .char-anim-chip-dot {
    background: var(--md-sys-color-primary);
  }

  /* Collapsible M3 Disclosure */
  details.m3-disclosure {
    margin-top: 16px;
    border: 1.5px solid var(--md-sys-color-subtle-border);
    border-radius: 16px;
    background: var(--md-sys-color-surface-container-low);
    overflow: hidden;
  }
  details.m3-disclosure > summary {
    list-style: none; display: flex; align-items: center; justify-content: space-between;
    gap: 10px; min-height: 52px; padding: 12px 16px;
    cursor: pointer; font-weight: 600; font-size: 0.92rem;
    color: var(--md-sys-color-on-surface); user-select: none;
  }
  details.m3-disclosure > summary::-webkit-details-marker { display: none; }
  details.m3-disclosure[open] > summary {
    border-bottom: 1.5px solid var(--md-sys-color-subtle-border);
  }
  details.m3-disclosure > summary:hover {
    background: var(--md-sys-color-subtle-hover);
  }
  details.m3-disclosure > summary .m3-chevron {
    width: 22px; height: 22px; transition: transform 0.2s ease;
  }
  details.m3-disclosure[open] > summary .m3-chevron { transform: rotate(180deg); }
  .disclosure-body { padding: 16px; }

  /* Fleet & Saved Albums */
  .fleet-grid {
    display: grid; grid-template-columns: repeat(auto-fill, minmax(min(220px, 100%), 1fr));
    gap: 10px; margin-top: 10px; min-width: 0;
  }
  .fleet-pill {
    position: relative; overflow: hidden; min-width: 0; max-width: 100%;
    background: var(--md-sys-color-surface-container-low);
    border: 1.5px solid var(--md-sys-color-subtle-border);
    border-radius: 14px; padding: 12px 14px; cursor: pointer;
    transition: border-color 0.15s ease, background-color 0.15s ease;
    display: flex; flex-direction: column; gap: 4px; text-align: left;
  }
  .fleet-pill[data-accented="true"] {
    border-left: 9px solid var(--pill-border, var(--md-sys-color-subtle-border));
    background: var(--pill-tint, var(--md-sys-color-surface-container-low));
  }
  .fleet-pill[data-accented="true"]:hover {
    background: var(--pill-tint, var(--md-sys-color-subtle-hover));
    border-color: var(--pill-border, var(--md-sys-color-hover-outline));
  }
  .fleet-pill[data-accented="true"].selected,
  .fleet-pill[data-accented="true"].selected:hover {
    border-width: 2.5px; border-left-width: 9px;
    box-shadow: 0 0 0 3px var(--pill-tint, transparent), 0 0 0 5px var(--pill-border, transparent);
  }
  .frame-badge {
    display: inline-flex; align-items: center; justify-content: center; flex-shrink: 0;
    min-width: 24px; height: 24px; padding: 0 7px; border-radius: 12px;
    font-size: 0.74rem; font-weight: 800; letter-spacing: 0.02em;
    background: var(--pill-border, var(--md-sys-color-outline));
    color: var(--pill-tint, var(--md-sys-color-surface));
  }
  .fleet-pill:hover {
    border-color: var(--md-sys-color-hover-outline);
    background: var(--md-sys-color-subtle-hover);
  }
  .fleet-pill.selected {
    border-color: var(--md-sys-color-accent-text);
    background: var(--md-sys-color-secondary-container);
  }
  .fleet-pill.selected:hover {
    border-color: var(--md-sys-color-accent-text);
    background: var(--md-sys-color-tonal-hover);
  }
  .fleet-pill.selected[data-accented="true"],
  .fleet-pill.selected[data-accented="true"]:hover {
    border-color: var(--pill-border, var(--md-sys-color-accent-text));
    background: var(--pill-tint, var(--md-sys-color-secondary-container));
  }
  .fleet-pill[data-accented="true"] .fleet-pill-meta {
    color: var(--pill-accent, var(--md-sys-color-accent-text));
  }
  .fleet-pill.locked {
    border-style: dashed;
  }
  .fleet-pill.locked[data-accented="true"] {
    border-left-style: solid;
  }
  .fleet-pill-top > span:first-child { min-width: 0; flex: 1 1 auto; }
  .fleet-pill.fleet-row { cursor: default; }
  .fleet-pill.fleet-row:hover {
    background: var(--md-sys-color-surface-container-low); border-color: var(--md-sys-color-subtle-border);
  }
  .fleet-pill.fleet-row.selected:not([data-accented]):hover {
    background: var(--md-sys-color-secondary-container); border-color: var(--md-sys-color-accent-text);
  }
  .fleet-pill.fleet-row[data-accented="true"]:hover {
    background: var(--pill-tint); border-color: var(--pill-border);
  }
  .fleet-row-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-top: 8px; min-height: 40px; }
  .fleet-current-chip {
    display: inline-flex; align-items: center; min-height: 32px; padding: 4px 12px; border-radius: 999px;
    font-size: 0.78rem; font-weight: 700;
    background: var(--pill-border, var(--md-sys-color-accent-text));
    color: var(--pill-tint, var(--md-sys-color-surface));
  }
  .fleet-host-wrap { display: flex; flex-direction: column; min-width: 0; }
  .fleet-host { overflow-wrap: anywhere; line-height: 1.25; }
  .fleet-self-tag { font-size: 0.74rem; font-weight: 600; }
  .fleet-pill-meta .meta-line { display: block; overflow-wrap: anywhere; }
  .fleet-lock-badge {
    display: inline-flex; align-items: center; gap: 4px; flex-shrink: 0;
    font-size: 0.72rem; font-weight: 600; padding: 2px 8px; border-radius: 999px;
    background: var(--md-sys-color-surface-container-high);
    color: var(--md-sys-color-on-surface-variant);
    border: 1px solid var(--md-sys-color-subtle-border);
  }
  .fleet-pill-top {
    display: flex; align-items: center; justify-content: space-between;
    font-weight: 700; font-size: 0.9rem; color: var(--md-sys-color-on-surface); gap: 6px;
  }
  .fleet-pill-meta { font-size: 0.76rem; color: var(--md-sys-color-accent-text); font-weight: 600; }
  .fleet-pill-sub { font-size: 0.76rem; color: var(--md-sys-color-on-surface-variant); }
  button.icon-remove-btn, .icon-remove-btn {
    --btn-bg: transparent;
    --btn-fg: var(--md-sys-color-on-surface-variant);
    --btn-border: transparent;
    --btn-hover-bg: var(--md-sys-color-error-container);
    --btn-hover-fg: var(--md-sys-color-on-error-container);
    --btn-hover-border: var(--md-sys-color-danger-border);
    --btn-active-bg: var(--md-sys-color-danger-hover);
    min-width: 40px; min-height: 40px; padding: 8px;
  }
  .target-banner {
    margin-top: 12px; padding: 10px 14px; border-radius: 12px;
    font-size: 0.84rem; font-weight: 600;
    background: var(--md-sys-color-secondary-container);
    color: var(--md-sys-color-on-secondary-container);
    border: 1.5px solid var(--md-sys-color-tonal-border);
  }
  .frame-picker { display: inline-flex; align-items: center; gap: 8px; min-width: 0; }
  #header-frame-select {
    width: auto; min-width: 0; max-width: 100%; min-height: 44px; padding: 6px 34px 6px 12px;
    font-size: 0.88rem; font-weight: 700; border-width: 2.5px; text-overflow: ellipsis;
  }
  #active-target-banner, #broadcast-admin-note { margin: 0 0 14px; }
  #app-view[data-fleet-tied="true"] #fleet-card { border-top: 1.5px solid var(--md-sys-color-card-border); }
  #active-target-banner[data-tied="true"] {
    background: var(--active-frame-tint);
    color: var(--md-sys-color-on-surface);
    border-color: var(--active-frame-border);
    border-width: 2px; border-left-width: 9px;
  }
  #app-view[data-fleet-tied="true"] section[role="tabpanel"] > .m3-card {
    border-top: 7px solid var(--active-frame-border);
  }
  .album-input-row {
    display: flex; align-items: stretch; gap: 8px;
    min-width: 0; max-width: 100%; width: 100%;
  }
  .album-input-row input { flex: 1; min-width: 0; }
  .album-input-row button { flex-shrink: 0; white-space: nowrap; }
  .active-albums-bar {
    display: flex; flex-wrap: wrap; align-items: center; gap: 8px;
    margin-bottom: 10px; min-width: 0; max-width: 100%; width: 100%;
  }
  .active-albums-count {
    font-size: 0.76rem; font-weight: 600;
    color: var(--md-sys-color-on-surface-variant);
    margin-right: 2px;
  }
  .active-album-chip {
    display: inline-flex; align-items: center; gap: 6px;
    min-width: 0; max-width: 100%; overflow: hidden;
    padding: 5px 8px 5px 10px; border-radius: 999px; font-size: 0.8rem; font-weight: 600;
    background: var(--md-sys-color-surface-container-high);
    border: 1.5px solid var(--md-sys-color-success);
    color: var(--md-sys-color-on-surface);
  }
  .active-album-chip-text {
    flex: 0 1 auto; min-width: 0; max-width: 100%;
    overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  }
  .chip-remove-btn {
    border: none; background: transparent; color: var(--md-sys-color-on-surface-variant);
    cursor: pointer; padding: 2px; border-radius: 999px; display: inline-flex; align-items: center;
    justify-content: center; width: 22px; height: 22px; flex-shrink: 0;
  }
  .chip-remove-btn:hover { background: var(--md-sys-color-subtle-hover); color: var(--md-sys-color-on-surface); }
  .saved-albums-grid {
    display: grid; grid-template-columns: repeat(auto-fill, minmax(min(280px, 100%), 1fr));
    gap: 10px; margin-top: 4px; min-width: 0; width: 100%;
  }
  .saved-album-pill {
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
    min-width: 0; max-width: 100%; width: 100%; overflow: hidden;
    background: var(--md-sys-color-surface-container-low);
    border: 1.5px solid var(--md-sys-color-subtle-border);
    border-radius: 14px; padding: 10px 12px; cursor: pointer;
    transition: border-color 0.15s ease, background-color 0.15s ease;
  }
  .saved-album-pill:hover {
    border-color: var(--md-sys-color-hover-outline);
    background: var(--md-sys-color-subtle-hover);
  }
  .saved-album-pill.active {
    border-color: var(--md-sys-color-success);
    background: var(--md-sys-color-surface-container-high);
  }
  .saved-album-info {
    display: flex; flex-direction: column; gap: 3px;
    min-width: 0; max-width: 100%; flex: 1 1 0%; overflow: hidden;
  }
  .saved-album-title {
    display: flex; align-items: flex-start; gap: 8px; min-width: 0; max-width: 100%;
    font-weight: 600; font-size: 0.9rem; line-height: 1.3; color: var(--md-sys-color-on-surface);
  }
  .saved-album-service-icon {
    width: 20px; height: 20px; flex-shrink: 0; display: inline-flex;
    align-items: center; justify-content: center; margin-top: 1px;
  }
  .saved-album-title-text {
    display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical;
    overflow: hidden; overflow-wrap: anywhere; min-width: 0;
  }
  .saved-album-meta {
    display: block; min-width: 0; max-width: 100%;
    font-size: 0.74rem; color: var(--md-sys-color-on-surface-variant);
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
    padding-left: 28px;
  }
  .saved-album-actions { display: flex; align-items: center; gap: 4px; flex-shrink: 0; flex-wrap: wrap; max-width: 100%; }
  .saved-use-btn { min-height: 36px; padding: 6px 12px; font-size: 0.78rem; }

  /* Banners, Logs & Modals */
  .warn-banner {
    background: var(--md-sys-color-warn-container);
    color: var(--md-sys-color-on-warn-container);
    border: 1.5px solid var(--md-sys-color-warn-border);
    padding: 12px 16px; border-radius: 14px; font-size: 0.86rem;
    margin-bottom: 16px; cursor: pointer;
  }
  .confirm-banner {
    margin-top: 12px; padding: 12px 14px; border-radius: 12px;
    font-size: 0.88rem; font-weight: 600; display: none;
    background: var(--md-sys-color-success-container);
    color: var(--md-sys-color-on-success-container);
    border: 1.5px solid var(--md-sys-color-success-border);
  }
  .confirm-banner.error {
    background: var(--md-sys-color-error-container);
    color: var(--md-sys-color-on-error-container);
    border-color: var(--md-sys-color-danger-border);
  }
  .toast {
    position: fixed; top: 18px; left: 50%; transform: translateX(-50%); z-index: 9999;
    padding: 12px 22px; border-radius: 999px; font-weight: 600; font-size: 0.9rem;
    background: var(--md-sys-color-surface-container-highest);
    color: var(--md-sys-color-on-surface);
    border: 1.5px solid var(--md-sys-color-success);
    box-shadow: 0 10px 28px rgba(0, 0, 0, 0.35);
    display: none; text-align: center; min-width: 240px; max-width: 92vw;
  }
  pre.log-box {
    background: var(--md-sys-color-surface-container-low);
    border: 1.5px solid var(--md-sys-color-subtle-border);
    border-radius: 14px; padding: 14px; font-size: 0.78rem;
    color: var(--md-sys-color-on-surface-variant);
    overflow-x: auto; max-height: 260px; white-space: pre-wrap;
    font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  }
  .webframe-url-pill {
    color: var(--md-sys-color-accent-text); font-size: 0.86rem; font-weight: 600;
    text-decoration: none; background: var(--md-sys-color-surface-container-low);
    padding: 10px 14px; border-radius: 12px;
    border: 1.5px solid var(--md-sys-color-control-border);
    display: inline-block; word-break: break-all;
    transition: border-color 0.15s ease, background-color 0.15s ease;
  }
  a.webframe-url-pill:hover {
    border-color: var(--md-sys-color-hover-outline);
    background: var(--md-sys-color-subtle-hover);
  }
  .modal-backdrop {
    position: fixed; inset: 0; z-index: 9500;
    background: var(--backdrop-bg); backdrop-filter: blur(4px);
    display: flex; align-items: center; justify-content: center; padding: 18px;
  }
  .modal-card {
    width: 100%; max-width: 440px;
    background: var(--md-sys-color-surface-container);
    border: 1.5px solid var(--md-sys-color-card-border);
    border-radius: 24px; padding: 24px;
    box-shadow: 0 20px 48px rgba(0, 0, 0, 0.45);
  }
  .modal-card h3 {
    font-size: 1.12rem; font-weight: 700; color: var(--md-sys-color-on-surface);
    margin-bottom: 10px; display: flex; align-items: center; gap: 8px;
  }
  .modal-card p {
    font-size: 0.92rem; color: var(--md-sys-color-on-surface-variant);
    line-height: 1.55; margin-bottom: 20px;
  }
  .modal-actions { display: flex; justify-content: flex-end; gap: 10px; flex-wrap: wrap; }
  .sys-meta-row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 14px; }
  #login-view { max-width: 420px; margin: 48px auto; }
  .hidden { display: none !important; }

  /* Mobile Ergonomics (<= 680px) */
  @media (max-width: 680px) {
    body {
      padding: 12px 12px calc(92px + env(safe-area-inset-bottom, 0px));
    }
    .top-app-bar { margin-bottom: 12px; padding: 4px 2px 12px; gap: 10px; }
    .brand-cluster h1 { font-size: 1.12rem; }
    .desktop-tabs-wrap { display: none; }
    .m3-nav-bar {
      position: fixed; left: 0; right: 0; bottom: 0; z-index: 8000;
      display: grid; grid-template-columns: repeat(3, minmax(0, 1fr));
      height: calc(74px + env(safe-area-inset-bottom, 0px));
      padding: 6px 8px env(safe-area-inset-bottom, 0px);
      background: var(--nav-bg); backdrop-filter: blur(12px);
      border-top: 1.5px solid var(--md-sys-color-card-border);
    }
    button.m3-nav-tab, .m3-nav-tab {
      --btn-bg: transparent;
      --btn-fg: var(--md-sys-color-on-surface-variant);
      --btn-border: transparent;
      --btn-hover-bg: transparent;
      --btn-hover-fg: var(--md-sys-color-on-surface);
      --btn-hover-border: transparent;
      --btn-active-bg: transparent;
      border-radius: 14px;
      padding: 4px 2px; min-height: 56px;
      display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 4px;
      font-size: 0.75rem; font-weight: 600;
    }
    .m3-nav-tab:hover:not([aria-selected="true"]) .m3-nav-pill {
      background: var(--md-sys-color-subtle-hover);
    }
    .m3-nav-pill {
      width: 64px; height: 32px; border-radius: 999px;
      display: inline-flex; align-items: center; justify-content: center;
      transition: background-color 0.16s ease, color 0.16s ease;
    }
    .m3-nav-tab[aria-selected="true"] { color: var(--md-sys-color-on-surface); }
    .m3-nav-tab[aria-selected="true"] .m3-nav-pill {
      background: var(--md-sys-color-secondary-container);
      color: var(--md-sys-color-on-secondary-container);
    }
    .stats-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .form-grid { grid-template-columns: minmax(0, 1fr); }
    input[type="text"], input[type="password"], input[type="number"], input[type="time"], select {
      font-size: 16px; min-height: 48px;
    }
    button, .m3-btn { min-height: 48px; }
    .icon-remove-btn { min-width: 48px; min-height: 48px; }
    .m3-card { padding: 16px; border-radius: 18px; }

    /* Header: row 1 = fleet chip + sign-out (icon), row 2 = theme switch + language */
    .top-app-bar { flex-direction: column; align-items: stretch; }
    .header-actions { width: 100%; gap: 8px; flex-wrap: wrap; align-items: center; }
    .frame-picker { order: 1; flex: 1 1 calc(100% - 64px); min-width: 0; max-width: calc(100% - 64px); }
    #header-frame-select { flex: 1 1 auto; min-width: 0; min-height: 48px; }
    #btn-signout { order: 2; flex: 0 0 auto; min-width: 48px; padding: 8px 14px; }
    #btn-signout .btn-label {
      position: absolute; width: 1px; height: 1px; overflow: hidden;
      clip: rect(0 0 0 0); clip-path: inset(50%); white-space: nowrap;
    }
    .header-actions .theme-switch-wrap { order: 3; flex: 0 0 auto; }
    #header-lang-select { order: 4; flex: 1 1 120px; min-width: 110px; }

    /* Controls: roomy, evenly sized, wrap-safe buttons */
    .stat-label { letter-spacing: 0.02em; }
    .stat-val { font-size: 0.88rem; }
    .transport-row { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
    .transport-row #btn-pause { grid-column: 1 / -1; order: -1; min-height: 52px; }
    .btn-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
    .recent-btn-row { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
    .btn-grid > button, .transport-row > button, .recent-btn-row > button {
      border-radius: 26px; padding: 10px 14px; min-height: 52px;
      line-height: 1.2; text-align: center;
    }
    .btn-grid > button .btn-label, .transport-row > button .btn-label, .recent-btn-row > button .btn-label { min-width: 0; overflow-wrap: anywhere; }
    .card-header { flex-wrap: wrap; gap: 10px; }
    .m3-nav-tab span:not(.m3-nav-pill) {
      max-width: 100%; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; font-size: 0.72rem;
    }
  }
  @media (max-width: 480px) {
    .album-input-row { flex-direction: column; }
    .album-input-row button { width: 100%; }
  }
  @media (max-width: 400px) {
    body { padding-left: 10px; padding-right: 10px; }
    .m3-card { padding: 14px; }
    .btn-grid { grid-template-columns: minmax(0, 1fr); }
    .m3-nav-pill { width: 52px; }
    .stat-box { padding: 10px 12px; }
    .webframe-url-pill { font-size: 0.8rem; }
  }
  @media (max-width: 680px) {
    .fleet-grid { grid-template-columns: minmax(0, 1fr); }
    .saved-albums-grid { grid-template-columns: minmax(0, 1fr); }
    .saved-album-pill { flex-wrap: wrap; align-items: flex-start; gap: 8px; }
    .saved-album-info { flex: 1 1 100%; width: 100%; min-width: 0; max-width: 100%; }
    .saved-album-meta { padding-left: 28px; max-width: 100%; }
    .saved-album-actions { width: 100%; justify-content: flex-end; }
  }
  @media (prefers-reduced-motion: reduce) {
    *, *::before, *::after { transition: none !important; animation: none !important; }
  }
</style>
</head>
<body>
<a href="#main-content" class="skip-link" data-i18n="skip_to_main">Skip to main content</a>
<div class="container">
  <!-- LOGIN VIEW -->
  <div id="login-view" class="m3-card hidden">
    <div class="card-header">
      <h2><svg class="m3-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M18 8h-1V6c0-2.76-2.24-5-5-5S7 3.24 7 6v2H6c-1.1 0-2 .9-2 2v10c0 1.1.9 2 2 2h12c1.1 0 2-.9 2-2V10c0-1.1-.9-2-2-2zm-6 9c-1.1 0-2-.9-2-2s.9-2 2-2 2 .9 2 2-.9 2-2 2zm3.1-9H8.9V6c0-1.71 1.39-3.1 3.1-3.1s3.1 1.39 3.1 3.1v2z"/></svg><span data-i18n="login_title">Photo Frame Sign In</span></h2>
      <div style="display:flex; align-items:center; gap:6px;">
        <label class="theme-switch-wrap" for="login-theme-switch" title="Toggle Dark Theme" data-i18n-title="title_toggle_theme">
          <svg class="m3-icon-sm" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M6.76 4.84l-1.8-1.79-1.41 1.41 1.79 1.79 1.42-1.41zM4 10.5H1v2h3v-2zm9-9.95h-2V3.5h2V.55zm7.45 3.91l-1.41-1.41-1.79 1.79 1.41 1.41 1.79-1.79zm-3.21 13.7l1.79 1.8 1.41-1.41-1.8-1.79-1.4 1.4zM20 10.5v2h3v-2h-3zm-8-5c-3.31 0-6 2.69-6 6s2.69 6 6 6 6-2.69 6-6-2.69-6-6-6zm-1 16.95h2V19.5h-2v2.95zm-7.45-3.91l1.41 1.41 1.79-1.8-1.41-1.41-1.79 1.8z"/></svg>
          <md-switch id="login-theme-switch" icons role="switch" aria-checked="true" aria-label="Dark theme" onchange="onThemeSwitchChange(this)" onclick="onThemeSwitchFallbackClick(event, this)" onkeydown="onThemeSwitchFallbackKey(event, this)">
            <svg class="m3-switch-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24" slot="off-icon"><path fill="currentColor" d="M6.76 4.84l-1.8-1.79-1.41 1.41 1.79 1.79 1.42-1.41zM4 10.5H1v2h3v-2zm9-9.95h-2V3.5h2V.55zm7.45 3.91l-1.41-1.41-1.79 1.79 1.41 1.41 1.79-1.79zm-3.21 13.7l1.79 1.8 1.41-1.41-1.8-1.79-1.4 1.4zM20 10.5v2h3v-2h-3zm-8-5c-3.31 0-6 2.69-6 6s2.69 6 6 6 6-2.69 6-6-2.69-6-6-6zm-1 16.95h2V19.5h-2v2.95zm-7.45-3.91l1.41 1.41 1.79-1.8-1.41-1.41-1.79 1.8z"/></svg>
            <svg class="m3-switch-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24" slot="on-icon"><path fill="currentColor" d="M12 3a9 9 0 1 0 9 9c0-.46-.04-.92-.1-1.36a5.389 5.389 0 0 1-4.4 2.26 5.403 5.403 0 0 1-3.14-9.8c-.44-.06-.9-.1-1.36-.1z"/></svg>
          </md-switch>
          <svg class="m3-icon-sm" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M12 3a9 9 0 1 0 9 9c0-.46-.04-.92-.1-1.36a5.389 5.389 0 0 1-4.4 2.26 5.403 5.403 0 0 1-3.14-9.8c-.44-.06-.9-.1-1.36-.1z"/></svg>
        </label>
        <select id="login-lang-select" aria-label="Language" onchange="setLanguage(this.value, true, true)" style="width:auto; min-height:42px; padding:6px 10px; font-size:0.84rem;">
          <option value="en">English</option>
          <option value="zh">中文</option>
          <option value="ja">日本語</option>
          <option value="ko">한국어</option>
          <option value="es">Español</option>
          <option value="de">Deutsch</option>
        </select>
      </div>
    </div>
    <div id="default-pw-hint" class="warn-banner hidden" data-i18n-html="default_pw_hint">
      Default password is <b>admin</b>. You can change it after signing in.
    </div>
    <form id="login-form" onsubmit="handleLogin(event)">
      <div class="form-group" style="margin-bottom: 16px;">
        <label for="login-password" data-i18n="lbl_password">Password</label>
        <input type="password" id="login-password" data-i18n-placeholder="ph_password" placeholder="Enter password" required autocomplete="current-password">
      </div>
      <button type="submit" class="primary" style="width: 100%;" data-i18n="btn_signin">Sign In</button>
    </form>
  </div>

  <!-- MAIN DASHBOARD VIEW -->
  <div id="app-view" class="hidden">
    <header class="top-app-bar" role="banner">
      <div class="brand-cluster">
        <svg class="m3-icon m3-icon-brand" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M19 3H5c-1.1 0-2 .9-2 2v14c0 1.1.9 2 2 2h14c1.1 0 2-.9 2-2V5c0-1.1-.9-2-2-2zm0 16H5V5h14v14zm-5.04-6.71-2.75 3.54-1.96-2.36L6.5 17h11l-3.54-4.71z"/></svg>
        <h1 data-i18n="portal_title">Photo Frame Portal</h1>
        <span id="state-badge" class="badge" role="status" aria-live="polite"><span class="status-dot" aria-hidden="true"></span><span class="badge-text">Loading...</span></span>
      </div>
      <div class="header-actions">
        <div class="frame-picker" id="header-frame-picker">
          <span id="header-frame-badge" class="frame-badge hidden" aria-hidden="true">A</span>
          <select id="header-frame-select" aria-label="Frame being controlled" onchange="onHeaderFrameChange(this)"></select>
        </div>
        <label class="theme-switch-wrap" for="header-theme-switch" title="Toggle Dark Theme" data-i18n-title="title_toggle_theme">
          <svg class="m3-icon-sm" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M6.76 4.84l-1.8-1.79-1.41 1.41 1.79 1.79 1.42-1.41zM4 10.5H1v2h3v-2zm9-9.95h-2V3.5h2V.55zm7.45 3.91l-1.41-1.41-1.79 1.79 1.41 1.41 1.79-1.79zm-3.21 13.7l1.79 1.8 1.41-1.41-1.8-1.79-1.4 1.4zM20 10.5v2h3v-2h-3zm-8-5c-3.31 0-6 2.69-6 6s2.69 6 6 6 6-2.69 6-6-2.69-6-6-6zm-1 16.95h2V19.5h-2v2.95zm-7.45-3.91l1.41 1.41 1.79-1.8-1.41-1.41-1.79 1.8z"/></svg>
          <md-switch id="header-theme-switch" icons role="switch" aria-checked="true" aria-label="Dark theme" onchange="onThemeSwitchChange(this)" onclick="onThemeSwitchFallbackClick(event, this)" onkeydown="onThemeSwitchFallbackKey(event, this)">
            <svg class="m3-switch-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24" slot="off-icon"><path fill="currentColor" d="M6.76 4.84l-1.8-1.79-1.41 1.41 1.79 1.79 1.42-1.41zM4 10.5H1v2h3v-2zm9-9.95h-2V3.5h2V.55zm7.45 3.91l-1.41-1.41-1.79 1.79 1.41 1.41 1.79-1.79zm-3.21 13.7l1.79 1.8 1.41-1.41-1.8-1.79-1.4 1.4zM20 10.5v2h3v-2h-3zm-8-5c-3.31 0-6 2.69-6 6s2.69 6 6 6 6-2.69 6-6-2.69-6-6-6zm-1 16.95h2V19.5h-2v2.95zm-7.45-3.91l1.41 1.41 1.79-1.8-1.41-1.41-1.79 1.8z"/></svg>
            <svg class="m3-switch-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24" slot="on-icon"><path fill="currentColor" d="M12 3a9 9 0 1 0 9 9c0-.46-.04-.92-.1-1.36a5.389 5.389 0 0 1-4.4 2.26 5.403 5.403 0 0 1-3.14-9.8c-.44-.06-.9-.1-1.36-.1z"/></svg>
          </md-switch>
          <svg class="m3-icon-sm" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M12 3a9 9 0 1 0 9 9c0-.46-.04-.92-.1-1.36a5.389 5.389 0 0 1-4.4 2.26 5.403 5.403 0 0 1-3.14-9.8c-.44-.06-.9-.1-1.36-.1z"/></svg>
        </label>
        <select id="header-lang-select" aria-label="Language" onchange="setLanguage(this.value, true, true)" style="width:auto; min-height:42px; padding:6px 10px; font-size:0.84rem;">
          <option value="en">English</option>
          <option value="zh">中文</option>
          <option value="ja">日本語</option>
          <option value="ko">한국어</option>
          <option value="es">Español</option>
          <option value="de">Deutsch</option>
        </select>
        <button type="button" id="btn-signout" class="btn-sm outlined" onclick="handleLogout()">
          <svg class="m3-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M17 7l-1.41 1.41L18.17 11H8v2h10.17l-2.58 2.58L17 17l5-5zM4 5h8V3H4c-1.1 0-2 .9-2 2v14c0 1.1.9 2 2 2h8v-2H4V5z"/></svg><span class="btn-label" data-i18n="btn_signout">Sign Out</span>
        </button>
      </div>
    </header>

    <div id="default-pw-banner" class="warn-banner hidden" role="button" tabindex="0" onclick="openPasswordTab()" onkeydown="if(event.key==='Enter'||event.key===' '){event.preventDefault();openPasswordTab();}" data-i18n-html="default_pw_banner">
      You are currently using the default password (<b>admin</b>). Open the <b>Frames &amp; Admin</b> tab to set a custom password.
    </div>

    <!-- DESKTOP M3 TOP TABS -->
    <div class="desktop-tabs-wrap">
      <md-tabs id="desktop-m3-tabs" aria-label="Portal sections" onchange="onDesktopTabChange(this)">
        <md-primary-tab id="tab-control" active onclick="onDesktopTabFallback('control', 0)">
          <span class="tab-inline-icon" aria-hidden="true"><svg class="m3-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M15 7.5V2H9v5.5l3 3 3-3zM7.5 9H2v6h5.5l3-3-3-3zM9 16.5V22h6v-5.5l-3-3-3 3zM16.5 9l-3 3 3 3H22V9h-5.5z"/></svg></span>
          <span data-i18n="nav_control">Remote</span>
        </md-primary-tab>
        <md-primary-tab id="tab-display" onclick="onDesktopTabFallback('display', 1)">
          <span class="tab-inline-icon" aria-hidden="true"><svg class="m3-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M3 17v2h6v-2H3zM3 5v2h10V5H3zm10 16v-2h8v-2h-8v-2h-2v6h2zM7 9v2H3v2h4v2h2V9H7zm14 4v-2H11v2h10zm-6-4h2V7h4V5h-4V3h-2v6z"/></svg></span>
          <span data-i18n="nav_display">Settings</span>
        </md-primary-tab>
        <md-primary-tab id="tab-system" onclick="onDesktopTabFallback('system', 2)">
          <span class="tab-inline-icon" aria-hidden="true"><svg class="m3-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M19.14 12.94c.04-.3.06-.61.06-.94 0-.32-.02-.64-.07-.94l2.03-1.58a.49.49 0 0 0 .12-.61l-1.92-3.32a.488.488 0 0 0-.59-.22l-2.39.96c-.5-.38-1.03-.7-1.62-.94l-.36-2.54a.484.484 0 0 0-.48-.41h-3.84c-.24 0-.43.17-.47.41l-.36 2.54c-.59.24-1.13.57-1.62.94l-2.39-.96c-.22-.08-.47 0-.59.22L2.74 8.87c-.12.21-.08.47.12.61l2.03 1.58c-.05.3-.09.63-.09.94s.02.64.07.94l-2.03 1.58a.49.49 0 0 0-.12.61l1.92 3.32c.12.22.37.29.59.22l2.39-.96c.5.38 1.03.7 1.62.94l.36 2.54c.05.24.24.41.48.41h3.84c.24 0 .44-.17.47-.41l.36-2.54c.59-.24 1.13-.56 1.62-.94l2.39.96c.22.08.47 0 .59-.22l1.92-3.32c.12-.22.07-.47-.12-.61l-2.01-1.58zM12 15.6c-1.98 0-3.6-1.62-3.6-3.6s1.62-3.6 3.6-3.6 3.6 1.62 3.6 3.6-1.62 3.6-3.6 3.6z"/></svg></span>
          <span data-i18n="nav_system">Frames &amp; Admin</span>
        </md-primary-tab>
      </md-tabs>
    </div>

    <main id="main-content" tabindex="-1">
      <div id="active-target-banner" class="target-banner hidden" role="status" aria-live="polite"></div>

      <!-- TAB 1: REMOTE -->
      <section id="panel-control" role="tabpanel" aria-labelledby="tab-control">
        <div class="m3-card">
          <div class="card-header">
            <h2><svg class="m3-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M15 7.5V2H9v5.5l3 3 3-3zM7.5 9H2v6h5.5l3-3-3-3zM9 16.5V22h6v-5.5l-3-3-3 3zM16.5 9l-3 3 3 3H22V9h-5.5z"/></svg><span data-i18n="sec_remote">Quick Remote Controls</span></h2>
          </div>
          <div class="stats-grid" id="stats-grid">
            <div class="stat-box">
              <div class="stat-label" data-i18n="stat_album">Album Media</div>
              <div class="stat-val" id="stat-album">—</div>
            </div>
            <div class="stat-box">
              <div class="stat-label" data-i18n="stat_layout">Layout Mode</div>
              <div class="stat-val" id="stat-layout">—</div>
            </div>
            <div class="stat-box">
              <div class="stat-label" data-i18n="stat_night">Night Schedule</div>
              <div class="stat-val" id="stat-night">—</div>
            </div>
            <div class="stat-box">
              <div class="stat-label" data-i18n="stat_display">Display</div>
              <div class="stat-val" id="stat-display">—</div>
            </div>
          </div>

          <div class="transport-row">
            <button type="button" onclick="sendAction('prev')">
              <svg class="m3-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M6 6h2v12H6zm3.5 6l8.5 6V6z"/></svg><span class="btn-label" data-i18n="btn_prev">Previous</span>
            </button>
            <button type="button" class="primary" onclick="sendAction('pause_toggle')" id="btn-pause">
              <svg class="m3-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M8 5v14l11-7z M6 19h4V5H6v14zm8-14v14h4V5h-4z"/></svg><span class="btn-label" data-i18n="btn_pause">Pause / Resume</span>
            </button>
            <button type="button" onclick="sendAction('next')">
              <svg class="m3-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M6 18l8.5-6L6 6v12zM16 6v12h2V6h-2z"/></svg><span class="btn-label" data-i18n="btn_next">Next Slide</span>
            </button>
          </div>
          <div class="btn-grid">
            <button type="button" id="btn-wake-sleep" class="warn" onclick="sendAction('toggle_night')">
              <svg class="m3-icon-sm" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M12 3a9 9 0 1 0 9 9c0-.46-.04-.92-.1-1.36a5.389 5.389 0 0 1-4.4 2.26 5.403 5.403 0 0 1-3.14-9.8c-.44-.06-.9-.1-1.36-.1z"/></svg><span class="btn-label" data-i18n="btn_wake_sleep">Wake / Sleep</span>
            </button>
            <button type="button" class="tonal" onclick="sendAction('resync')">
              <svg class="m3-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M12 4V1L8 5l4 4V6c3.31 0 6 2.69 6 6 0 1.01-.25 1.97-.7 2.8l1.46 1.46C19.54 15.03 20 13.57 20 12c0-4.42-3.58-8-8-8zm0 14c-3.31 0-6-2.69-6-6 0-1.01.25-1.97.7-2.8L5.24 7.74C4.46 8.97 4 10.43 4 12c0 4.42 3.58 8 8 8v3l4-4-4-4v3z"/></svg><span class="btn-label" data-i18n="btn_resync">Sync Album</span>
            </button>
            <button type="button" class="tonal" onclick="playDemoShowcase()">
              <svg class="m3-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M19 9l1.25-2.75L23 5l-2.75-1.25L19 1l-1.25 2.75L15 5l2.75 1.25L19 9zm-7.5.5L9 4 6.5 9.5 1 12l5.5 2.5L9 20l2.5-5.5L17 12l-5.5-2.5zM19 15l-1.25 2.75L15 19l2.75 1.25L19 23l1.25-2.75L23 19l-2.75-1.25L19 15z"/></svg><span class="btn-label" data-i18n="btn_demo">Play Demo Showcase</span>
            </button>
            <button type="button" onclick="sendAction('test_videos')">
              <svg class="m3-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M18 4l2 4h-3l-2-4h-2l2 4h-3l-2-4H8l2 4H7L5 4H4c-1.1 0-1.99.9-1.99 2L2 18c0 1.1.9 2 2 2h16c1.1 0 2-.9 2-2V4h-4z"/></svg><span class="btn-label" data-i18n="btn_test_vid">Test Video Tiles</span>
            </button>
          </div>
          <div class="recent-stream-box">
            <div class="recent-stream-title">
              <svg class="m3-icon-sm" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M11.99 2C6.47 2 2 6.48 2 12s4.47 10 9.99 10C17.52 22 22 17.52 22 12S17.52 2 11.99 2zM12 20c-4.42 0-8-3.58-8-8s3.58-8 8-8 8 3.58 8 8-3.58 8-8 8zm.5-13H11v6l5.25 3.15.75-1.23-4.5-2.67z"/></svg>
              <span data-i18n="sec_recent_stream">Stream Recent Photos</span>
            </div>
            <div id="recent-stream-banner" class="recent-banner hidden" role="status" aria-live="polite">
              <span class="recent-banner-left"><span class="status-dot" aria-hidden="true"></span><span id="recent-stream-text"></span></span>
              <button type="button" id="btn-recent-stop" class="btn-sm danger" onclick="sendAction('recent_stop')">
                <svg class="m3-icon-sm" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M6 6h12v12H6z"/></svg><span class="btn-label" data-i18n="btn_recent_stop">Stop Recent</span>
              </button>
            </div>
            <div class="recent-btn-row">
              <button type="button" id="btn-recent-5" class="tonal" onclick="sendAction('recent_5')">
                <svg class="m3-icon-sm" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M15 1H9v2h6V1zm-4 13h2V8h-2v6zm8.03-6.61 1.42-1.42c-.43-.51-.9-.99-1.41-1.41l-1.42 1.42A8.962 8.962 0 0 0 12 4c-4.97 0-9 4.03-9 9s4.02 9 9 9a8.994 8.994 0 0 0 7.03-14.61zM12 20c-3.87 0-7-3.13-7-7s3.13-7 7-7 7 3.13 7 7-3.13 7-7 7z"/></svg><span class="btn-label" data-i18n="btn_recent_5">Recent (5 min)</span>
              </button>
              <button type="button" id="btn-recent-10" class="tonal" onclick="sendAction('recent_10')">
                <svg class="m3-icon-sm" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M11.99 2C6.47 2 2 6.48 2 12s4.47 10 9.99 10C17.52 22 22 17.52 22 12S17.52 2 11.99 2zM12 20c-4.42 0-8-3.58-8-8s3.58-8 8-8 8 3.58 8 8-3.58 8-8 8zm.5-13H11v6l5.25 3.15.75-1.23-4.5-2.67z"/></svg><span class="btn-label" data-i18n="btn_recent_10">Recent (10 min)</span>
              </button>
              <button type="button" id="btn-recent-stop-all" class="outlined hidden" onclick="sendAction('recent_stop')">
                <svg class="m3-icon-sm" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M6 6h12v12H6z"/></svg><span class="btn-label" data-i18n="btn_recent_stop">Stop Recent</span>
              </button>
            </div>
          </div>
        </div>

        <div class="m3-card" id="timeline-heatmap-card">
          <div class="card-header">
            <h2><svg class="m3-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M19 3H5c-1.1 0-2 .9-2 2v14c0 1.1.9 2 2 2h14c1.1 0 2-.9 2-2V5c0-1.1-.9-2-2-2zM9 17H7v-7h2v7zm4 0h-2V7h2v10zm4 0h-2v-4h2v4z"/></svg><span data-i18n="sec_timeline_heatmap">Photo Creation Timeline Heat Map</span></h2>
            <span id="heatmap-coverage-badge" class="badge">0%</span>
          </div>
          <p class="card-sub-desc" data-i18n="heatmap_desc">
            Full-spectrum distribution of photos shown in slideshows versus your complete available photo timeline by creation date.
          </p>
          <div class="heatmap-summary-grid">
            <div class="stat-box">
              <div class="stat-label" data-i18n="stat_hm_span">Timeline Span</div>
              <div class="stat-val" id="stat-hm-span">—</div>
            </div>
            <div class="stat-box">
              <div class="stat-label" data-i18n="stat_hm_dated">Dated Library</div>
              <div class="stat-val" id="stat-hm-dated">—</div>
            </div>
            <div class="stat-box">
              <div class="stat-label" data-i18n="stat_hm_shown">Unique Shown</div>
              <div class="stat-val" id="stat-hm-shown">—</div>
            </div>
            <div class="stat-box">
              <div class="stat-label" data-i18n="stat_hm_plays">Total Displays</div>
              <div class="stat-val" id="stat-hm-plays">—</div>
            </div>
          </div>
          <div class="heatmap-legend-row">
            <div class="heatmap-legend-items">
              <span class="heatmap-legend-item"><span class="heatmap-swatch lib"></span><span data-i18n="hm_legend_lib">Available Timeline</span></span>
              <span class="heatmap-legend-item"><span class="heatmap-swatch shown-1"></span><span data-i18n="hm_legend_low">Shown (Low)</span></span>
              <span class="heatmap-legend-item"><span class="heatmap-swatch shown-2"></span><span data-i18n="hm_legend_med">Medium</span></span>
              <span class="heatmap-legend-item"><span class="heatmap-swatch shown-4"></span><span data-i18n="hm_legend_high">High Heat</span></span>
            </div>
            <span id="heatmap-bucket-count"></span>
          </div>
          <div class="heatmap-spectrum-wrap">
            <div id="heatmap-bars-track" class="heatmap-bars-track" role="img" aria-label="Photo Creation Timeline Heat Map"></div>
            <div class="heatmap-axis-row">
              <span id="heatmap-axis-start">—</span>
              <span id="heatmap-axis-mid">—</span>
              <span id="heatmap-axis-end">—</span>
            </div>
          </div>
          <div id="heatmap-detail-pill" class="heatmap-detail-pill">
            <span id="heatmap-detail-text" data-i18n="hm_hover_hint">Tap or hover any timeline bar or calendar cell to inspect creation-date coverage.</span>
          </div>
          <div id="heatmap-matrix-section" class="hidden">
            <div class="heatmap-Matrix-title" data-i18n="hm_matrix_title">Year × Month Creation-Date Heat Grid</div>
            <div class="heatmap-matrix-wrap" id="heatmap-matrix-wrap"></div>
          </div>
        </div>
      </section>

      <!-- TAB 2: SETTINGS -->
      <section id="panel-display" role="tabpanel" aria-labelledby="tab-display" class="hidden">
        <div class="m3-card">
          <div class="card-header">
            <h2><svg class="m3-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M3 17v2h6v-2H3zM3 5v2h10V5H3zm10 16v-2h8v-2h-8v-2h-2v6h2zM7 9v2H3v2h4v2h2V9H7zm14 4v-2H11v2h10zm-6-4h2V7h4V5h-4V3h-2v6z"/></svg><span data-i18n="sec_settings">Album, Collage &amp; Schedule</span></h2>
          </div>
          <div id="broadcast-settings-note" class="target-banner hidden" style="margin-bottom: 14px;" data-i18n="broadcast_settings_note">
            Broadcast Mode: Showing shared slideshow, collage, video, and schedule settings. Select an individual frame to edit its Album URL, Hostname, Rotation, or APK Update.
          </div>
          <form id="settings-form" onsubmit="saveSettings(event)">
            <div class="form-grid">
              <div class="form-group full" id="group-album">
                <label for="cfg-album" id="lbl-album-dynamic" data-i18n="lbl_album">Google Photos Shared Album URL (leave blank or 'demo' for Demo Showcase Pack)</label>
                <div id="active-albums-bar" class="active-albums-bar hidden"></div>
                <div id="cfg-album-row" class="album-input-row">
                  <input type="text" id="cfg-album" oninput="autoExtractBaiduPwd()" onkeydown="if(event.key==='Enter'){event.preventDefault();addAlbumFromInput();}" data-i18n-placeholder="ph_album" placeholder="https://photos.app.goo.gl/... (or leave blank for Demo Showcase)">
                  <button type="button" id="btn-add-album" class="tonal" onclick="addAlbumFromInput()" data-i18n="btn_add_album">+ Add Album</button>
                </div>
              </div>

              <div class="form-group hidden" id="group-pwd">
                <label for="cfg-pwd" data-i18n="lbl_pwd">Baidu Pan Extract Code (pwd)</label>
                <input type="text" id="cfg-pwd" maxlength="16" data-i18n-placeholder="ph_pwd" placeholder="4-char code (optional if ?pwd= is in URL)">
              </div>

              <div class="form-group full" id="group-saved-albums">
                <label style="display:flex; align-items:center; justify-content:space-between; gap:8px; flex-wrap:wrap;">
                  <span data-i18n="lbl_saved_albums">Saved Connected Albums &amp; Folders (Encrypted Locally)</span>
                  <span id="active-album-title-badge" class="badge active hidden" style="font-size:0.75rem;"></span>
                </label>
                <div id="saved-albums-list" class="saved-albums-grid"></div>
              </div>

              <div class="form-group">
                <label for="cfg-layout" data-i18n="lbl_layout">Layout / Collage Style</label>
                <select id="cfg-layout">
                  <option value="collage" data-i18n="opt_layout_collage">Collage Mix (All 9 Grids + Portrait Singles)</option>
                  <option value="photo-wall" data-i18n="opt_layout_photo_wall">Google Photo Wall (Max 3 Prints)</option>
                  <option value="single" data-i18n="opt_layout_single">Single Full-Screen Only</option>
                  <option value="trio" data-i18n="opt_layout_trio">Grid Trio (1 Landscape + 2 Portraits)</option>
                  <option value="classic-5" data-i18n="opt_layout_classic5">Grid Classic 5 (1 Hero + 2P + 2L)</option>
                  <option value="mosaic-7" data-i18n="opt_layout_mosaic7">Grid Mosaic 7 (Alternating Splits + Feature)</option>
                  <option value="sidebar-9" data-i18n="opt_layout_sidebar9">Grid Sidebar 9 (Stacked Left + Feature Right)</option>
                  <option value="mondrian-8" data-i18n="opt_layout_mondrian8">Grid Mondrian 8 (Symmetrical Mosaic)</option>
                  <option value="grid-3-2-3" data-i18n="opt_layout_323">Grid 3-2-3 (3P + 2L + 3P)</option>
                  <option value="stack" data-i18n="opt_layout_stack">Stack 2 (2 Landscapes)</option>
                  <option value="triple" data-i18n="opt_layout_triple">Stack 3 (3 Landscapes)</option>
                  <option value="bento" data-i18n="opt_layout_bento">Bento 4 (4 Landscapes)</option>
                </select>
              </div>

              <div class="form-group">
                <label for="cfg-duration" data-i18n="lbl_duration">Slide Duration (seconds)</label>
                <input type="number" id="cfg-duration" min="3" max="3600" step="1" value="15" required>
              </div>

              <div class="form-group full">
                <div class="switch-field-row">
                  <label for="cfg-shuffle" data-i18n="lbl_shuffle">Shuffle Photos &amp; Videos Randomly</label>
                  <input type="checkbox" id="cfg-shuffle" class="m3-toggle" role="switch">
                </div>
              </div>

              <div class="form-group full">
                <div class="switch-field-row">
                  <label for="cfg-char-anim-enabled" data-i18n="lbl_char_anim_enabled">Animated 2D Character Overlay (Collages &amp; Wall)</label>
                  <input type="checkbox" id="cfg-char-anim-enabled" class="m3-toggle" role="switch" onchange="syncCharAnimFieldsVisibility()">
                </div>
              </div>

              <div class="form-group full hidden" id="group-char-anim-styles">
                <label data-i18n="lbl_char_anim_styles">Character Styles (Cropped Photo Heads)</label>
                <div id="char-anim-chips" class="char-anim-chips" role="group" aria-label="Character Styles">
                  <button type="button" class="char-anim-chip active" data-char-style="chibi" aria-pressed="true" onclick="toggleCharAnimChip(this)"><span class="char-anim-chip-dot"></span><span data-i18n="char_style_chibi">Chibi Hoodie</span></button>
                  <button type="button" class="char-anim-chip active" data-char-style="doodle" aria-pressed="true" onclick="toggleCharAnimChip(this)"><span class="char-anim-chip-dot"></span><span data-i18n="char_style_doodle">Sketch Doodle</span></button>
                  <button type="button" class="char-anim-chip active" data-char-style="astronaut" aria-pressed="true" onclick="toggleCharAnimChip(this)"><span class="char-anim-chip-dot"></span><span data-i18n="char_style_astronaut">Space Explorer</span></button>
                  <button type="button" class="char-anim-chip active" data-char-style="hero" aria-pressed="true" onclick="toggleCharAnimChip(this)"><span class="char-anim-chip-dot"></span><span data-i18n="char_style_hero">Mini Superhero</span></button>
                  <button type="button" class="char-anim-chip active" data-char-style="party" aria-pressed="true" onclick="toggleCharAnimChip(this)"><span class="char-anim-chip-dot"></span><span data-i18n="char_style_party">Party Buddy</span></button>
                </div>
                <div id="hint-char-anim-styles" style="margin-top:6px; font-size:0.78rem; color:var(--md-sys-color-on-surface-variant);" data-i18n="hint_char_anim_styles">Characters peek out of and hop between tile borders on collage &amp; Photo Wall styles.</div>
              </div>

              <div class="form-group full">
                <div class="switch-field-row">
                  <label for="cfg-night-enabled" data-i18n="lbl_night_enabled">Enable Scheduled Night Mode</label>
                  <input type="checkbox" id="cfg-night-enabled" class="m3-toggle" role="switch" onchange="syncNightFieldsVisibility()">
                </div>
              </div>

              <div class="form-group" id="group-night-start">
                <label for="cfg-night-start" data-i18n="lbl_night_start">Night Mode Start (Sleep)</label>
                <input type="time" id="cfg-night-start" value="22:00" required>
              </div>

              <div class="form-group" id="group-night-end">
                <label for="cfg-night-end" data-i18n="lbl_night_end">Night Mode End (Wake)</label>
                <input type="time" id="cfg-night-end" value="06:00" required>
              </div>

              <div class="form-group full" id="group-timezone">
                <label for="cfg-timezone" data-i18n="lbl_timezone">Frame Timezone (Night Schedule &amp; Clock)</label>
                <select id="cfg-timezone">
                  <option value="auto" id="opt-tz-auto" data-i18n="opt_tz_auto">Auto — Detect from Frame IP Location</option>
                  <option value="Asia/Shanghai">Asia/Shanghai (China Standard Time, UTC+8)</option>
                  <option value="America/Los_Angeles">America/Los_Angeles (US Pacific Time)</option>
                  <option value="America/Denver">America/Denver (US Mountain Time)</option>
                  <option value="America/Chicago">America/Chicago (US Central Time)</option>
                  <option value="America/New_York">America/New_York (US Eastern Time)</option>
                  <option value="Asia/Tokyo">Asia/Tokyo (Japan Standard Time, UTC+9)</option>
                  <option value="Asia/Seoul">Asia/Seoul (Korea Standard Time, UTC+9)</option>
                  <option value="Asia/Hong_Kong">Asia/Hong_Kong (Hong Kong Time, UTC+8)</option>
                  <option value="Asia/Taipei">Asia/Taipei (Taipei Time, UTC+8)</option>
                  <option value="Asia/Singapore">Asia/Singapore (Singapore Time, UTC+8)</option>
                  <option value="Europe/London">Europe/London (UK Time)</option>
                  <option value="Europe/Berlin">Europe/Berlin (Central European Time)</option>
                  <option value="Europe/Madrid">Europe/Madrid (Central European Time)</option>
                  <option value="Europe/Paris">Europe/Paris (Central European Time)</option>
                  <option value="Australia/Sydney">Australia/Sydney (Australian Eastern Time)</option>
                  <option value="UTC">UTC (Coordinated Universal Time)</option>
                </select>
              </div>
            </div>

            <details id="advanced-settings-disclosure" class="m3-disclosure">
              <summary>
                <span data-i18n="sec_advanced_options">Advanced Display &amp; Network Options</span>
                <svg class="m3-chevron" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M7.41 8.59L12 13.17l4.59-4.58L18 10l-6 6-6-6 1.41-1.41z"/></svg>
              </summary>
              <div class="disclosure-body">
                <div class="form-grid">
                  <div class="form-group">
                    <label for="cfg-transition" data-i18n="lbl_transition">Slide Transition</label>
                    <select id="cfg-transition">
                      <option value="none" data-i18n="opt_trans_none">None (Instant Cut — Default)</option>
                      <option value="fade" data-i18n="opt_trans_fade">Crossfade (Dissolve)</option>
                      <option value="fade-black" data-i18n="opt_trans_fade_black">Fade Through Black</option>
                      <option value="slide-left" data-i18n="opt_trans_slide_left">Slide Left</option>
                      <option value="slide-right" data-i18n="opt_trans_slide_right">Slide Right</option>
                      <option value="slide-up" data-i18n="opt_trans_slide_up">Slide Up</option>
                      <option value="wipe" data-i18n="opt_trans_wipe">Horizontal Wipe Reveal</option>
                      <option value="random" data-i18n="opt_trans_random">Random Transition Mix</option>
                    </select>
                  </div>

                  <div class="form-group">
                    <label for="cfg-fit" data-i18n="lbl_fit">Single-Photo Fit Mode</label>
                    <select id="cfg-fit">
                      <option value="contain-blur" data-i18n="opt_fit_blur">Contain over Dark Bokeh Backdrop</option>
                      <option value="contain" data-i18n="opt_fit_contain">Contain with Black Bars</option>
                      <option value="cover" data-i18n="opt_fit_cover">Center-Crop Full Screen (Cover)</option>
                    </select>
                  </div>

                  <div class="form-group" id="group-rotate">
                    <label for="cfg-rotate" data-i18n="lbl_rotate">Screen Rotation</label>
                    <select id="cfg-rotate">
                      <option value="0" data-i18n="opt_rot_0">0° (Landscape)</option>
                      <option value="180" data-i18n="opt_rot_180">180° (Landscape Inverted)</option>
                      <option value="270" data-i18n="opt_rot_270">270° (Portrait)</option>
                      <option value="90" data-i18n="opt_rot_90">90° (Portrait Flipped)</option>
                    </select>
                  </div>

                  <div class="form-group">
                    <label for="cfg-videos" data-i18n="lbl_videos">Video Mode</label>
                    <select id="cfg-videos">
                      <option value="play" data-i18n="opt_vid_play">Play Live Video in Tiles (FFmpeg RAM)</option>
                      <option value="skip" data-i18n="opt_vid_skip">Skip Videos</option>
                      <option value="still" data-i18n="opt_vid_still">Show Static Video Thumbnail</option>
                    </select>
                  </div>

                  <div class="form-group">
                    <label for="cfg-max-vid" data-i18n="lbl_max_vid">Max Video Duration (seconds)</label>
                    <input type="number" id="cfg-max-vid" min="3" max="120" step="1" value="20" required>
                  </div>

                  <div class="form-group full" id="group-video-audio">
                    <div class="switch-field-row">
                      <label for="cfg-video-audio" data-i18n="lbl_video_audio">Play Video Audio</label>
                      <input type="checkbox" id="cfg-video-audio" class="m3-toggle" role="switch" onchange="syncVideoAudioFieldsVisibility()">
                    </div>
                  </div>

                  <div class="form-group full" id="group-video-volume">
                    <div style="display:flex; align-items:center; justify-content:space-between; gap:10px;">
                      <label for="cfg-video-volume" data-i18n="lbl_video_volume" style="margin:0;">Video Audio Volume</label>
                      <span id="cfg-video-volume-val" class="badge" style="font-size:0.78rem; padding:3px 10px;">30%</span>
                    </div>
                    <input type="range" id="cfg-video-volume" min="0" max="100" step="5" value="30" oninput="syncVideoVolumeLabel(this.value)" style="width:100%; accent-color:var(--md-sys-color-primary); cursor:pointer;">
                  </div>

                  <div class="form-group">
                    <label for="cfg-refresh" data-i18n="lbl_refresh">Album Auto-Sync Interval (hours)</label>
                    <input type="number" id="cfg-refresh" min="0" max="168" step="0.5" value="12" required>
                  </div>

                  <div class="form-group" id="group-device-name">
                    <label for="cfg-device-name" data-i18n="lbl_device_name">Device Hostname (.local — auto-numbers on conflict)</label>
                    <input type="text" id="cfg-device-name" data-i18n-placeholder="ph_device_name" placeholder="photoframe (or e.g. living-room)">
                  </div>

                  <div class="form-group">
                    <label for="cfg-language" data-i18n="lbl_language">Language</label>
                    <select id="cfg-language" onchange="setLanguage(this.value, true, true)">
                      <option value="en">English</option>
                      <option value="zh">中文 (简体)</option>
                      <option value="ja">日本語</option>
                      <option value="ko">한국어</option>
                      <option value="es">Español</option>
                      <option value="de">Deutsch</option>
                    </select>
                  </div>
                </div>
              </div>
            </details>

            <div style="margin-top: 18px; display: flex; align-items: center; gap: 12px; flex-wrap: wrap;">
              <button type="submit" id="btn-save-settings" class="primary">
                <svg class="m3-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M17 3H5c-1.11 0-2 .9-2 2v14c0 1.1.89 2 2 2h14c1.1 0 2-.9 2-2V7l-4-4zm-5 16c-1.66 0-3-1.34-3-3s1.34-3 3-3 3 1.34 3 3-1.34 3-3 3zm3-10H5V5h10v4z"/></svg><span class="btn-label" data-i18n="btn_save_settings">Save &amp; Apply Settings</span>
              </button>
            </div>
            <div id="settings-confirm-banner" class="confirm-banner" role="status" aria-live="polite"></div>
          </form>
        </div>
      </section>

      <!-- TAB 3: FRAMES & ADMIN -->
      <section id="panel-system" role="tabpanel" aria-labelledby="tab-system" class="hidden">
      <!-- FRAME FLEET (Frames & Admin tab) -->
      <section class="m3-card hidden" id="fleet-card" aria-labelledby="sec-fleet-heading">
        <div class="card-header">
          <h2 id="sec-fleet-heading"><svg class="m3-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M4 6h18V4H4c-1.1 0-2 .9-2 2v11H0v3h14v-3H4V6zm19 2h-6c-.55 0-1 .45-1 1v10c0 .55.45 1 1 1h6c.55 0 1-.45 1-1V9c0-.55-.45-1-1-1zm-1 9h-4v-7h4v7z"/></svg><span data-i18n="sec_fleet">Connected Photo Frames (LAN Fleet)</span></h2>
          <div style="display:flex; gap:8px; flex-wrap:wrap;">
            <button type="button" onclick="scanFleetNodes()" id="btn-scan-fleet" class="btn-sm tonal">
              <svg class="m3-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M15.5 14h-.79l-.28-.27A6.471 6.471 0 0 0 16 9.5 6.5 6.5 0 1 0 9.5 16c1.61 0 3.09-.59 4.23-1.57l.27.28v.79l5 4.99L20.49 19l-4.99-5zm-6 0C7.01 14 5 11.99 5 9.5S7.01 5 9.5 5 14 7.01 14 9.5 11.99 14 9.5 14z"/></svg><span class="btn-label" data-i18n="btn_scan_fleet">Scan LAN</span>
            </button>
            <button type="button" onclick="toggleAddPeerRow()" id="btn-add-peer" class="btn-sm outlined">
              <svg class="m3-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M19 13h-6v6h-2v-6H5v-2h6V5h2v6h6v2z"/></svg><span class="btn-label" data-i18n="btn_add_peer">Add IP</span>
            </button>
          </div>
        </div>
        <div id="add-peer-row" class="hidden" style="display:flex; gap:8px; margin-bottom:12px; flex-wrap:wrap;">
          <input type="text" id="add-peer-input" style="flex:1; min-width:200px;" data-i18n-placeholder="ph_add_peer" placeholder="192.168.86.x or photoframe-2.local:8080">
          <button type="button" class="primary" onclick="addManualPeer()" data-i18n="btn_connect_peer">Connect Frame</button>
        </div>
        <p class="card-sub-desc" data-i18n="fleet_manage_hint">Switch frames from the header menu. Use this list to add, unlock, or remove frames.</p>
        <div id="fleet-nodes-grid" class="fleet-grid"></div>
      </section>

        <div id="broadcast-admin-note" class="target-banner hidden" role="status" aria-live="polite" data-i18n="broadcast_admin_note">
          Broadcast Mode: Web Viewer, app update, and Exit are per-frame controls. Pick a single frame in the header to use them.
        </div>

        <div class="m3-card" id="webframe-card">
          <div class="card-header">
            <h2><svg class="m3-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M21 3H3c-1.1 0-2 .9-2 2v3h2V5h18v14h-7v2h7c1.1 0 2-.9 2-2V5c0-1.1-.9-2-2-2zM1 18v3h3c0-1.66-1.34-3-3-3zm0-4v2c2.76 0 5 2.24 5 5h2c0-3.87-3.13-7-7-7zm0-4v2c4.97 0 9 4.03 9 9h2c0-6.08-4.93-11-11-11z"/></svg><span data-i18n="sec_webframe">Web Slideshow Viewer (/frame)</span></h2>
            <div style="display:flex; align-items:center; gap:10px;">
              <span id="webframe-state-badge" class="badge"><span class="status-dot" aria-hidden="true"></span><span class="badge-text">OFF</span></span>
              <md-switch id="sw-webframe-power" role="switch" aria-checked="false" aria-label="Toggle Web Slideshow Viewer" onchange="onWebFrameSwitchChange(this)" onclick="onWebFrameSwitchFallbackClick(event, this)" onkeydown="onWebFrameSwitchFallbackKey(event, this)"></md-switch>
            </div>
          </div>
          <p class="card-sub-desc" data-i18n="webframe_desc">
            Stream your album directly in any browser on your Wi-Fi without signing in. Each browser gets an independent order (videos render as static poster frames).
          </p>
          <div class="form-grid" style="margin-bottom:14px;">
            <div class="form-group">
              <label for="cfg-webframe-profile" data-i18n="lbl_webframe_profile">Picture Quality &amp; Device Profile</label>
              <select id="cfg-webframe-profile" onchange="updateWebFrameProfileLive(this.value)">
                <option value="auto" data-i18n="opt_wf_auto">Auto — Smart Match (1080p HD on Modern Screens, 768p on Legacy Tablets)</option>
                <option value="hd" data-i18n="opt_wf_hd">1080p HD — Full Resolution, Crossfade &amp; All 9 Collages</option>
                <option value="legacy" data-i18n="opt_wf_legacy">768p Standard — Lightweight Mode for Older Tablets</option>
              </select>
            </div>
            <div class="form-group" id="group-webframe-url">
              <label data-i18n="lbl_webframe_url">Web Viewer Address</label>
              <a id="webframe-path-link" href="/frame" target="_blank" rel="noopener" class="webframe-url-pill">http://localhost:8080/frame</a>
            </div>
            <div class="form-group">
              <label for="cfg-weather-city" data-i18n="lbl_weather_city">Weather Overlay City (/frame)</label>
              <div style="display:flex; gap:8px;">
                <input type="text" id="cfg-weather-city" style="flex:1;" data-i18n-placeholder="ph_weather_city" placeholder="Auto (IP Location) or e.g. San Francisco / 上海 闵行">
                <button type="button" class="btn-sm tonal" onclick="updateWebFrameWeatherLive()" data-i18n="btn_save_weather">Save City</button>
              </div>
            </div>
            <div class="form-group">
              <label for="cfg-weather-unit" data-i18n="lbl_weather_unit">Temperature Unit (/frame)</label>
              <select id="cfg-weather-unit" onchange="updateWebFrameWeatherLive()">
                <option value="auto" data-i18n="opt_wu_auto">Auto (°C for China/Intl, °F for US)</option>
                <option value="C" data-i18n="opt_wu_c">°C (Celsius)</option>
                <option value="F" data-i18n="opt_wu_f">°F (Fahrenheit)</option>
              </select>
            </div>
            <div class="form-group">
              <label for="cfg-webframe-language" data-i18n="lbl_language">Language</label>
              <select id="cfg-webframe-language" onchange="setLanguage(this.value, true, true)">
                <option value="en">English</option>
                <option value="zh">中文 (简体)</option>
                <option value="ja">日本語</option>
                <option value="ko">한국어</option>
                <option value="es">Español</option>
                <option value="de">Deutsch</option>
              </select>
            </div>
            <div class="form-group">
              <label for="cfg-webframe-scale" data-i18n="lbl_webframe_scale">Clock &amp; Weather Tile Size (/frame)</label>
              <select id="cfg-webframe-scale" onchange="updateWebFrameScaleLive(this.value)">
                <option value="small" data-i18n="opt_wfs_small">Small (0.75× Compact)</option>
                <option value="medium" selected data-i18n="opt_wfs_medium">Medium (1.0× Standard — Default)</option>
                <option value="large" data-i18n="opt_wfs_large">Large (1.35× Extra Large)</option>
              </select>
            </div>
            <div class="form-group full" style="margin-top:2px;">
              <label class="checkbox-label" for="cfg-vpn-only-admin" style="display:flex; align-items:center; gap:10px; cursor:pointer;">
                <input type="checkbox" id="cfg-vpn-only-admin" onchange="updateWebFrameVpnOnlyLive(this.checked)" style="width:18px; height:18px;">
                <span data-i18n="lbl_vpn_only_admin">VPN-Only Admin Access (Redirect local Wi-Fi clients on :8080 to /frame and block Admin APIs)</span>
              </label>
            </div>
          </div>
          <div class="transport-row" id="webframe-remote-row" style="margin-bottom: 12px;">
            <button type="button" onclick="sendAction('web_frame_prev')">
              <svg class="m3-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M6 6h2v12H6zm3.5 6l8.5 6V6z"/></svg><span class="btn-label" data-i18n="btn_prev">Previous</span>
            </button>
            <button type="button" class="primary" id="btn-wf-pause" onclick="sendAction('web_frame_pause_toggle')">
              <svg class="m3-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M8 5v14l11-7z M6 19h4V5H6v14zm8-14v14h4V5h-4z"/></svg><span class="btn-label" data-i18n="btn_pause">Pause / Resume</span>
            </button>
            <button type="button" onclick="sendAction('web_frame_next')">
              <svg class="m3-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M6 18l8.5-6L6 6v12zM16 6v12h2V6h-2z"/></svg><span class="btn-label" data-i18n="btn_next">Next Slide</span>
            </button>
          </div>
          <div class="btn-grid">
            <button type="button" id="btn-wf-night" class="warn" onclick="sendAction('web_frame_toggle_night')">
              <svg class="m3-icon-sm" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M12 3a9 9 0 1 0 9 9c0-.46-.04-.92-.1-1.36a5.389 5.389 0 0 1-4.4 2.26 5.403 5.403 0 0 1-3.14-9.8c-.44-.06-.9-.1-1.36-.1z"/></svg><span class="btn-label" data-i18n="btn_wake_sleep">Wake / Sleep</span>
            </button>
            <button type="button" id="btn-webframe-toggle" class="primary" onclick="toggleWebFramePower()">
              <svg class="m3-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M21 3H3c-1.1 0-2 .9-2 2v3h2V5h18v14h-7v2h7c1.1 0 2-.9 2-2V5c0-1.1-.9-2-2-2zM1 18v3h3c0-1.66-1.34-3-3-3zm0-4v2c2.76 0 5 2.24 5 5h2c0-3.87-3.13-7-7-7zm0-4v2c4.97 0 9 4.03 9 9h2c0-6.08-4.93-11-11-11z"/></svg><span class="btn-label" data-i18n="btn_wf_turn_on">Enable Web Viewer</span>
            </button>
            <button type="button" id="btn-open-webframe" class="tonal" onclick="openWebFrameViewer()">
              <svg class="m3-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M19 19H5V5h7V3H5c-1.11 0-2 .9-2 2v14c0 1.1.89 2 2 2h14c1.1 0 2-.9 2-2v-7h-2v7zM14 3v2h3.59l-9.83 9.83 1.41 1.41L19 6.41V10h2V3h-7z"/></svg><span class="btn-label" data-i18n="btn_open_webframe">Launch Web Viewer (/frame)</span>
            </button>
          </div>
        </div>

        <div class="m3-card" id="card-password">
          <div class="card-header">
            <h2><svg class="m3-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M12 1L3 5v6c0 5.55 3.84 10.74 9 12 5.16-1.26 9-6.45 9-12V5l-9-4zm0 10.99h7c-.53 4.12-3.28 7.79-7 8.94V12H5V6.3l7-3.11v8.8z"/></svg><span data-i18n="sec_security">Security &amp; Change Password</span></h2>
          </div>
          <div id="broadcast-pw-note" class="target-banner hidden" role="status" aria-live="polite" data-i18n="broadcast_pw_note">
            Broadcast Mode: Password changes are disabled when managing all frames. Select an individual frame above to update its password.
          </div>
          <form id="pw-form" onsubmit="changePassword(event)">
            <div class="form-grid">
              <div class="form-group">
                <label for="pw-current" data-i18n="lbl_pw_current">Current Password</label>
                <input type="password" id="pw-current" required autocomplete="current-password">
              </div>
              <div class="form-group">
                <label for="pw-new" data-i18n="lbl_pw_new">New Password</label>
                <input type="password" id="pw-new" minlength="4" required data-i18n-placeholder="ph_pw_new" placeholder="At least 4 characters" autocomplete="new-password">
              </div>
              <div class="form-group">
                <label for="pw-confirm" data-i18n="lbl_pw_confirm">Confirm New Password</label>
                <input type="password" id="pw-confirm" minlength="4" required autocomplete="new-password">
              </div>
            </div>
            <div style="margin-top: 16px;">
              <button type="submit" id="btn-save-pw" class="success">
                <svg class="m3-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M12 1L3 5v6c0 5.55 3.84 10.74 9 12 5.16-1.26 9-6.45 9-12V5l-9-4zm0 10.99h7c-.53 4.12-3.28 7.79-7 8.94V12H5V6.3l7-3.11v8.8z"/></svg><span class="btn-label" data-i18n="btn_save_pw">Update Password</span>
              </button>
            </div>
            <div id="pw-confirm-banner" class="confirm-banner" role="status" aria-live="polite"></div>
          </form>
        </div>

        <div class="m3-card" id="card-apk-update">
          <div class="card-header">
            <h2><svg class="m3-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M17 1.01L7 1c-1.1 0-2 .9-2 2v18c0 1.1.9 2 2 2h10c1.1 0 2-.9 2-2V3c0-1.1-.9-1.99-2-1.99zM17 19H7V5h10v14zm-1-6h-3V8h-2v5H8l4 4 4-4z"/></svg><span data-i18n="sec_update">App Auto-Update &amp; APK Installer</span></h2>
            <span id="stat-app-version" class="badge">v1.0.0</span>
          </div>
          <div class="form-grid">
            <div class="form-group full" id="group-update-url">
              <label for="cfg-update-url" id="lbl-update-url" data-i18n="lbl_update_url">APK Update Download Link (checked on startup &amp; every 6h)</label>
              <div style="display:flex; gap:10px; flex-wrap:wrap;">
                <input type="text" id="cfg-update-url" style="flex:1; min-width:220px;" placeholder="https://github.com/shanghai-noodle/androidTV-photo-slideshow-releases/releases/latest/download/...">
                <button type="button" id="btn-check-update" class="primary" onclick="checkUpdateNow()">
                  <svg class="m3-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M15.5 14h-.79l-.28-.27A6.471 6.471 0 0 0 16 9.5 6.5 6.5 0 1 0 9.5 16c1.61 0 3.09-.59 4.23-1.57l.27.28v.79l5 4.99L20.49 19l-4.99-5zm-6 0C7.01 14 5 11.99 5 9.5S7.01 5 9.5 5 14 7.01 14 9.5 11.99 14 9.5 14z"/></svg><span class="btn-label" id="btn-check-update-label" data-i18n="btn_check_update">Save Link &amp; Check Update</span>
                </button>
                <button type="button" id="btn-push-update-all" class="tonal hidden" onclick="pushUpdateAllFrames()">
                  <svg class="m3-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M12 4V1L8 5l4 4V6c3.31 0 6 2.69 6 6 0 1.01-.25 1.97-.7 2.8l1.46 1.46C19.54 15.03 20 13.57 20 12c0-4.42-3.58-8-8-8zm0 14c-3.31 0-6-2.69-6-6 0-1.01.25-1.97.7-2.8L5.24 7.74C4.46 8.97 4 10.43 4 12c0 4.42 3.58 8 8 8v3l4-4-4-4v3z"/></svg><span class="btn-label" data-i18n="btn_push_update_all">Push Update to All Frames</span>
                </button>
              </div>
              <div id="stat-update-status" style="font-size:0.82rem; color:var(--md-sys-color-on-surface-variant); margin-top:4px;">—</div>
            </div>
            <div class="form-group full" id="group-apk-upload" style="margin-top:4px;">
              <label for="apk-file-input" data-i18n="lbl_apk_upload">Or Upload &amp; Install APK File Directly</label>
              <div style="display:flex; gap:10px; align-items:center; flex-wrap:wrap;">
                <input type="file" id="apk-file-input" accept=".apk,application/vnd.android.package-archive" style="flex:1; min-width:220px;">
                <button type="button" id="btn-upload-apk" class="success" onclick="uploadAndInstallApk()">
                  <svg class="m3-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M9 16h6v-6h4l-7-7-7 7h4zm-4 2h14v2H5z"/></svg><span class="btn-label" data-i18n="btn_upload_apk">Upload &amp; Install APK</span>
                </button>
              </div>
            </div>
          </div>
          <div id="update-confirm-banner" class="confirm-banner" role="status" aria-live="polite"></div>
        </div>

        <div class="m3-card" id="card-system-control">
          <div class="card-header">
            <h2><svg class="m3-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M20 4H4c-1.1 0-2 .9-2 2v12c0 1.1.9 2 2 2h16c1.1 0 2-.9 2-2V6c0-1.1-.9-2-2-2zm0 14H4V8h16v10zm-2-1h-6v-2h6v2zM7.5 17l-1.41-1.41L8.67 13l-2.59-2.59L7.5 9l4 4-4 4z"/></svg><span data-i18n="sec_system">System Control &amp; RAM Log</span></h2>
            <button type="button" id="btn-refresh-log" class="btn-sm tonal" onclick="fetchStatus(false)">
              <svg class="m3-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M12 4V1L8 5l4 4V6c3.31 0 6 2.69 6 6 0 1.01-.25 1.97-.7 2.8l1.46 1.46C19.54 15.03 20 13.57 20 12c0-4.42-3.58-8-8-8zm0 14c-3.31 0-6-2.69-6-6 0-1.01.25-1.97.7-2.8L5.24 7.74C4.46 8.97 4 10.43 4 12c0 4.42 3.58 8 8 8v3l4-4-4-4v3z"/></svg><span class="btn-label" data-i18n="btn_refresh_log">Refresh Log</span>
            </button>
          </div>
          <div class="sys-meta-row">
            <span id="header-host-badge" class="badge host-badge">photoframe.local</span>
            <span id="header-version-badge" class="badge ver-badge">v1.0.0</span>
          </div>
          <pre class="log-box" id="log-box">Loading RAM log...</pre>
          <div class="btn-grid" style="margin-top: 16px;">
            <button type="button" id="btn-exit-app" class="danger" onclick="confirmExitFrame()">
              <svg class="m3-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M13 3h-2v10h2V3zm4.83 2.17-1.42 1.42A6.92 6.92 0 0 1 19 12c0 3.87-3.13 7-7 7A6.995 6.995 0 0 1 7.58 6.58L6.17 5.17A8.932 8.932 0 0 0 3 12a9 9 0 0 0 18 0c0-2.74-1.23-5.18-3.17-6.83z"/></svg><span class="btn-label" data-i18n="btn_exit_app">Exit Photo Frame</span>
            </button>
          </div>
          <div id="system-confirm-banner" class="confirm-banner" role="status" aria-live="polite"></div>
        </div>
      </section>
    </main>

    <!-- MOBILE M3 BOTTOM NAVIGATION BAR -->
    <nav id="mobile-bottom-nav" class="m3-nav-bar" aria-label="Portal sections">
      <div role="tablist" aria-label="Portal sections" style="display:contents;">
        <button type="button" role="tab" id="mob-tab-control" class="m3-nav-tab" aria-selected="true" aria-controls="panel-control" onclick="switchPortalTab('control')" onkeydown="onTabListKeyDown(event, 'control')">
          <span class="m3-nav-pill" aria-hidden="true"><svg class="m3-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M15 7.5V2H9v5.5l3 3 3-3zM7.5 9H2v6h5.5l3-3-3-3zM9 16.5V22h6v-5.5l-3-3-3 3zM16.5 9l-3 3 3 3H22V9h-5.5z"/></svg></span>
          <span data-i18n="nav_control">Remote</span>
        </button>
        <button type="button" role="tab" id="mob-tab-display" class="m3-nav-tab" aria-selected="false" aria-controls="panel-display" tabindex="-1" onclick="switchPortalTab('display')" onkeydown="onTabListKeyDown(event, 'display')">
          <span class="m3-nav-pill" aria-hidden="true"><svg class="m3-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M3 17v2h6v-2H3zM3 5v2h10V5H3zm10 16v-2h8v-2h-8v-2h-2v6h2zM7 9v2H3v2h4v2h2V9H7zm14 4v-2H11v2h10zm-6-4h2V7h4V5h-4V3h-2v6z"/></svg></span>
          <span data-i18n="nav_display">Settings</span>
        </button>
        <button type="button" role="tab" id="mob-tab-system" class="m3-nav-tab" aria-selected="false" aria-controls="panel-system" tabindex="-1" onclick="switchPortalTab('system')" onkeydown="onTabListKeyDown(event, 'system')">
          <span class="m3-nav-pill" aria-hidden="true"><svg class="m3-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M19.14 12.94c.04-.3.06-.61.06-.94 0-.32-.02-.64-.07-.94l2.03-1.58a.49.49 0 0 0 .12-.61l-1.92-3.32a.488.488 0 0 0-.59-.22l-2.39.96c-.5-.38-1.03-.7-1.62-.94l-.36-2.54a.484.484 0 0 0-.48-.41h-3.84c-.24 0-.43.17-.47.41l-.36 2.54c-.59.24-1.13.57-1.62.94l-2.39-.96c-.22-.08-.47 0-.59.22L2.74 8.87c-.12.21-.08.47.12.61l2.03 1.58c-.05.3-.09.63-.09.94s.02.64.07.94l-2.03 1.58a.49.49 0 0 0-.12.61l1.92 3.32c.12.22.37.29.59.22l2.39-.96c.5.38 1.03.7 1.62.94l.36 2.54c.05.24.24.41.48.41h3.84c.24 0 .44-.17.47-.41l.36-2.54c.59-.24 1.13-.56 1.62-.94l2.39.96c.22.08.47 0 .59-.22l1.92-3.32c.12-.22.07-.47-.12-.61l-2.01-1.58zM12 15.6c-1.98 0-3.6-1.62-3.6-3.6s1.62-3.6 3.6-3.6 3.6 1.62 3.6 3.6-1.62 3.6-3.6 3.6z"/></svg></span>
          <span data-i18n="nav_system">Frames &amp; Admin</span>
        </button>
      </div>
    </nav>
  </div>
</div>

<div id="exit-confirm-modal" class="modal-backdrop hidden" onclick="if (event.target === this) closeExitModal()">
  <div class="modal-card" role="dialog" aria-modal="true" aria-labelledby="exit-modal-title" aria-describedby="exit-modal-msg">
    <h3 id="exit-modal-title"><svg class="m3-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M13 3h-2v10h2V3zm4.83 2.17-1.42 1.42A6.92 6.92 0 0 1 19 12c0 3.87-3.13 7-7 7A6.995 6.995 0 0 1 7.58 6.58L6.17 5.17A8.932 8.932 0 0 0 3 12a9 9 0 0 0 18 0c0-2.74-1.23-5.18-3.17-6.83z"/></svg><span class="btn-label" data-i18n="btn_exit_app">Exit Photo Frame</span></h3>
    <p id="exit-modal-msg"></p>
    <div class="modal-actions">
      <button type="button" id="btn-exit-cancel" class="outlined" onclick="closeExitModal()">
        <span class="btn-label" data-i18n="btn_cancel">Cancel</span>
      </button>
      <button type="button" id="btn-exit-confirm" class="danger" onclick="executeConfirmedExit()">
        <svg class="m3-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M13 3h-2v10h2V3zm4.83 2.17-1.42 1.42A6.92 6.92 0 0 1 19 12c0 3.87-3.13 7-7 7A6.995 6.995 0 0 1 7.58 6.58L6.17 5.17A8.932 8.932 0 0 0 3 12a9 9 0 0 0 18 0c0-2.74-1.23-5.18-3.17-6.83z"/></svg><span class="btn-label" data-i18n="btn_exit_app">Exit Photo Frame</span>
      </button>
    </div>
  </div>
</div>

<div id="peer-auth-modal" class="modal-backdrop hidden" onclick="if (event.target === this) closePeerAuthModal()">
  <div class="modal-card" role="dialog" aria-modal="true" aria-labelledby="peer-auth-modal-title" aria-describedby="peer-auth-modal-msg">
    <h3 id="peer-auth-modal-title"><svg class="m3-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M18 8h-1V6c0-2.76-2.24-5-5-5S7 3.24 7 6v2H6c-1.1 0-2 .9-2 2v10c0 1.1.9 2 2 2h12c1.1 0 2-.9 2-2V10c0-1.1-.9-2-2-2zm-6 9c-1.1 0-2-.9-2-2s.9-2 2-2 2 .9 2 2-.9 2-2 2zm3.1-9H8.9V6c0-1.71 1.39-3.1 3.1-3.1s3.1 1.39 3.1 3.1v2z"/></svg><span class="btn-label" data-i18n="peer_auth_title">Unlock Photo Frame</span></h3>
    <p id="peer-auth-modal-msg"></p>
    <form id="peer-auth-form" onsubmit="submitPeerPassword(event)">
      <div class="form-group" style="margin-bottom:14px;">
        <label for="peer-auth-password" data-i18n="lbl_password">Password</label>
        <input type="password" id="peer-auth-password" autocomplete="current-password" required data-i18n-placeholder="ph_password" placeholder="Enter password">
      </div>
      <div id="peer-auth-error" class="inline-confirm-banner error" role="alert" style="display:none; margin-bottom:12px;"></div>
      <div class="modal-actions">
        <button type="button" id="btn-peer-auth-cancel" class="outlined" onclick="closePeerAuthModal()">
          <span class="btn-label" data-i18n="btn_cancel">Cancel</span>
        </button>
        <button type="submit" id="btn-peer-auth-submit" class="primary">
          <svg class="m3-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M18 8h-1V6c0-2.76-2.24-5-5-5S7 3.24 7 6v2H6c-1.1 0-2 .9-2 2v10c0 1.1.9 2 2 2h12c1.1 0 2-.9 2-2V10c0-1.1-.9-2-2-2zm-6 9c-1.1 0-2-.9-2-2s.9-2 2-2 2 .9 2 2-.9 2-2 2zm3.1-9H8.9V6c0-1.71 1.39-3.1 3.1-3.1s3.1 1.39 3.1 3.1v2z"/></svg><span class="btn-label" data-i18n="btn_unlock_peer">Unlock Frame</span>
        </button>
      </div>
    </form>
  </div>
</div>

<div id="toast" class="toast" role="status" aria-live="polite"></div>

<script>
const I18N = {
  en: {
    skip_to_main: "Skip to main content",
    login_title: "Photo Frame Sign In",
    default_pw_hint: "Default password is <b>admin</b>. You can change it after signing in.",
    lbl_password: "Password",
    ph_password: "Enter password",
    btn_signin: "Sign In",
    portal_title: "Photo Frame Portal",
    btn_signout: "Sign Out",
    default_pw_banner: "You are currently using the default password (<b>admin</b>). Open the <b>Frames & Admin</b> tab to set a custom password.",
    nav_sections_aria: "Portal sections",
    nav_control: "Remote",
    nav_display: "Settings",
    nav_system: "Frames & Admin",
    sec_remote: "Quick Remote Controls",
    stat_album: "Album Media",
    stat_layout: "Layout Mode",
    stat_night: "Night Schedule",
    stat_display: "Display",
    btn_wake_sleep: "Wake / Sleep",
    btn_wake_now: "Wake Screen Now",
    btn_sleep_now: "Sleep Screen",
    btn_prev: "Previous",
    btn_pause: "Pause / Resume",
    btn_next: "Next Slide",
    btn_resync: "Sync Album",
    btn_demo: "Play Demo Showcase",
    btn_test_vid: "Test Video Tiles",
    sec_recent_stream: "Stream Recent Photos",
    btn_recent_5: "Recent (5 min)",
    btn_recent_10: "Recent (10 min)",
    btn_recent_stop: "Stop Recent",
    recent_active_fmt: "Streaming newest {count} items • {time} left",
    recent_refreshing: "Checking for latest photos...",
    sec_settings: "Album, Collage & Schedule",
    sec_advanced_options: "Advanced Display & Network Options",
    lbl_album: "Google Photos Shared Album URL (leave blank or 'demo' for Demo Showcase Pack)",
    ph_album: "https://photos.app.goo.gl/... (or leave blank for Demo Showcase)",
    lbl_album_baidu: "Baidu Pan Shared Folder URL or Share Text (leave blank or 'demo' for Demo Showcase Pack)",
    ph_album_baidu: "https://pan.baidu.com/s/1... or ?pwd=xxxx (or leave blank for Demo Showcase)",
    lbl_device_name: "Device Hostname (.local — auto-numbers on conflict)",
    ph_device_name: "photoframe (or e.g. living-room)",
    lbl_language: "Language",
    lbl_layout: "Layout / Collage Style",
    opt_layout_collage: "Collage Mix (All 9 Grids + Portrait Singles)",
    opt_layout_photo_wall: "Google Photo Wall (Max 3 Prints)",
    opt_layout_single: "Single Full-Screen Only",
    opt_layout_trio: "Grid Trio (1 Landscape + 2 Portraits)",
    opt_layout_classic5: "Grid Classic 5 (1 Hero + 2P + 2L)",
    opt_layout_mosaic7: "Grid Mosaic 7 (Alternating Splits + Feature)",
    opt_layout_sidebar9: "Grid Sidebar 9 (Stacked Left + Feature Right)",
    opt_layout_mondrian8: "Grid Mondrian 8 (Symmetrical Mosaic)",
    opt_layout_323: "Grid 3-2-3 (3P + 2L + 3P)",
    opt_layout_stack: "Stack 2 (2 Landscapes)",
    opt_layout_triple: "Stack 3 (3 Landscapes)",
    opt_layout_bento: "Bento 4 (4 Landscapes)",
    lbl_duration: "Slide Duration (seconds)",
    lbl_transition: "Slide Transition",
    opt_trans_none: "None (Instant Cut — Default)",
    opt_trans_fade: "Crossfade (Dissolve)",
    opt_trans_fade_black: "Fade Through Black",
    opt_trans_slide_left: "Slide Left",
    opt_trans_slide_right: "Slide Right",
    opt_trans_slide_up: "Slide Up",
    opt_trans_wipe: "Horizontal Wipe Reveal",
    opt_trans_random: "Random Transition Mix",
    lbl_videos: "Video Mode",
    opt_vid_play: "Play Live Video in Tiles (FFmpeg RAM)",
    opt_vid_skip: "Skip Videos",
    opt_vid_still: "Show Static Video Thumbnail",
    lbl_max_vid: "Max Video Duration (seconds)",
    lbl_video_audio: "Play Video Audio",
    lbl_video_volume: "Video Audio Volume",
    lbl_fit: "Single-Photo Fit Mode",
    opt_fit_blur: "Contain over Dark Bokeh Backdrop",
    opt_fit_contain: "Contain with Black Bars",
    opt_fit_cover: "Center-Crop Full Screen (Cover)",
    lbl_rotate: "Screen Rotation",
    opt_rot_270: "270° (Portrait)",
    opt_rot_90: "90° (Portrait Flipped)",
    opt_rot_0: "0° (Landscape)",
    opt_rot_180: "180° (Landscape Inverted)",
    lbl_refresh: "Album Auto-Sync Interval (hours)",
    lbl_shuffle: "Shuffle Photos & Videos Randomly",
    lbl_char_anim_enabled: "Animated 2D Character Overlay (Collages & Wall)",
    lbl_char_anim_styles: "Character Styles (Cropped Photo Heads)",
    hint_char_anim_styles: "Characters peek out of and hop between tile borders on collage & Photo Wall styles.",
    char_style_chibi: "Chibi Hoodie",
    char_style_doodle: "Sketch Doodle",
    char_style_astronaut: "Space Explorer",
    char_style_hero: "Mini Superhero",
    char_style_party: "Party Buddy",
    lbl_night_enabled: "Enable Scheduled Night Mode",
    lbl_night_start: "Night Mode Start (Sleep)",
    lbl_night_end: "Night Mode End (Wake)",
    lbl_timezone: "Frame Timezone (Night Schedule & Clock)",
    opt_tz_auto: "Auto — Detect from Frame IP Location",
    opt_tz_auto_detected: "Auto — Frame IP Location ({tz})",
    btn_save_settings: "Save & Apply Settings",
    btn_saving_settings: "Saving & Applying...",
    btn_saved_settings: "Saved & Applied!",
    sec_security: "Security & Change Password",
    lbl_pw_current: "Current Password",
    lbl_pw_new: "New Password",
    ph_pw_new: "At least 4 characters",
    lbl_pw_confirm: "Confirm New Password",
    btn_save_pw: "Update Password",
    sec_system: "System Control & RAM Log",
    btn_refresh_log: "Refresh Log",
    btn_exit_app: "Exit Photo Frame",
    badge_night: "Night Mode (Sleeping)",
    badge_paused: "Paused",
    badge_active: "Active (Playing)",
    stat_items_fmt: "{prefix}{photos} items ({videos} videos)",
    stat_night_disabled: "Disabled (24/7 On)",
    msg_signed_in: "Signed in successfully",
    msg_invalid_pw: "Invalid password",
    msg_settings_saved_banner: "Settings saved & applied at {time}! Active source: {source} • Layout: {layout} ({duration}s)",
    msg_source_album: "Shared Album ({album})",
    msg_source_demo: "Built-in Demo Showcase Pack",
    msg_pw_mismatch: "New passwords do not match",
    msg_pw_updated: "Password updated successfully! Your session remains active.",
    confirm_exit_app: "Exit and close the Photo Frame application now? Its Web Control Portal will go offline until the app is started again.",
    confirm_exit_app_all: "Exit and close the Photo Frame application on ALL connected frames now? Their Web Control Portals will go offline until started again.",
    btn_cancel: "Cancel",
    badge_offline: "Offline (Closed)",
    msg_exited_offline: "Photo Frame closed. Its Web Control Portal is now offline until the app is started again.",
    sec_fleet: "Connected Photo Frames (LAN Fleet)",
    btn_scan_fleet: "Scan LAN",
    btn_add_peer: "Add IP",
    ph_add_peer: "192.168.86.x or photoframe-2.local:8080",
    btn_connect_peer: "Connect Frame",
    fleet_all_frames: "All Frames ({count})",
    fleet_all_sub: "Broadcast to all online frames",
    fleet_this_frame: "This Frame",
    chip_fleet_single: "LAN Frames",
    chip_fleet_multi: "{count} Frames",
    target_controlling_self: "Controlling: {host} ({ip} — This Frame)",
    target_controlling_peer: "Controlling Remote Frame: {host} ({ip})",
    target_controlling_all: "Broadcast Mode: Actions & shared settings apply to all {count} online frames simultaneously.",
    fleet_locked_badge: "Locked",
    fleet_locked_sub: "Different password • Tap to unlock",
    fleet_all_sub_locked: "{unlocked} unlocked • {locked} locked (skipped)",
    target_controlling_all_locked: "Broadcast Mode: Applies to {unlocked} unlocked frames ({locked} locked skipped).",
    peer_auth_title: "Unlock Photo Frame",
    peer_auth_desc: "Enter the admin password for {host} ({ip}) to manage this frame.",
    btn_unlock_peer: "Unlock Frame",
    msg_peer_unlocked: "Frame unlocked and connected",
    lbl_pwd: "Baidu Pan Extract Code (pwd)",
    ph_pwd: "4-char code (optional if ?pwd= is in URL)",
    sec_update: "App Auto-Update & APK Installer",
    lbl_update_url: "APK Update Download Link (checked on startup & every 6h)",
    lbl_update_git: "Git Auto-Update (pulls origin/main & restarts service on startup & every 6h)",
    lbl_update_broadcast: "Broadcast Auto-Update across all connected Raspberry Pi (Git) & Android TV (OTA APK) frames",
    btn_check_update: "Save Link & Check Update",
    btn_check_update_git: "Check & Pull Update Now",
    btn_push_update_all: "Push Update to All Frames",
    lbl_apk_upload: "Or Upload & Install APK File Directly",
    btn_upload_apk: "Upload & Install APK",
    msg_select_apk: "Please choose an .apk file first",
    sec_webframe: "Web Slideshow Viewer (/frame)",
    webframe_desc: "Stream your album directly in any browser on your Wi-Fi without signing in. Each browser gets an independent order (videos render as static poster frames).",
    lbl_webframe_switch: "Toggle Web Slideshow Viewer",
    lbl_webframe_profile: "Picture Quality & Device Profile",
    lbl_webframe_url: "Web Viewer Address",
    opt_wf_auto: "Auto — Smart Match (1080p HD on Modern Screens, 768p on Legacy Tablets)",
    opt_wf_hd: "1080p HD — Full Resolution, Crossfade & All 9 Collages",
    opt_wf_legacy: "768p Standard — Lightweight Mode for Older Tablets",
    btn_wf_turn_on: "Enable Web Viewer",
    btn_wf_turn_off: "Disable Web Viewer",
    btn_wf_open: "Launch /frame",
    btn_open_webframe: "Launch Web Viewer (/frame)",
    lbl_weather_city: "Weather Overlay City (/frame)",
    ph_weather_city: "Auto (IP Location) or e.g. San Francisco / 上海 闵行",
    lbl_weather_unit: "Temperature Unit (/frame)",
    opt_wu_auto: "Auto (°C for China/Intl, °F for US)",
    opt_wu_c: "°C (Celsius)",
    opt_wu_f: "°F (Fahrenheit)",
    btn_save_weather: "Save City",
    lbl_webframe_scale: "Clock & Weather Tile Size (/frame)",
    opt_wfs_small: "Small (0.75× Compact)",
    opt_wfs_medium: "Medium (1.0× Standard — Default)",
    opt_wfs_large: "Large (1.35× Extra Large)",
    lbl_vpn_only_admin: "VPN-Only Admin Access (Redirect local Wi-Fi clients on :8080 to /frame and block Admin APIs)",
    lbl_saved_albums: "Saved Connected Albums & Folders (Encrypted Locally)",
    saved_albums_empty: "No connected links saved yet. Successfully connected albums and folders are automatically encrypted and stored here.",
    btn_use_saved_album: "Switch",
    badge_saved_active: "Active",
    lbl_active_albums: "Active Albums ({count})",
    btn_add_album: "+ Add Album",
    btn_add_saved_album: "+ Add",
    badge_multi_active: "{count} albums active",
    msg_album_added: "Album added ({count} active)",
    msg_album_removed: "Album removed ({count} active)",
    msg_same_service_only: "Only {service} links are supported on this frame (cannot mix Google Photos & Baidu Pan).",
    msg_enter_album_url: "Enter an album or folder share URL first.",
    broadcast_settings_note: "Broadcast Mode: Showing shared slideshow, collage, video, and schedule settings. Select an individual frame to edit its Album URL, Hostname, Rotation, or APK Update.",
    broadcast_pw_note: "Broadcast Mode: Password changes are disabled when managing all frames. Select an individual frame above to update its password.",
    lbl_frame_picker: "Frame being controlled",
    opt_manage_frames: "Manage frames…",
    broadcast_admin_note: "Broadcast Mode: Web Viewer, app update, and Exit are per-frame controls. Pick a single frame in the header to use them.",
    btn_control_frame: "Control",
    badge_controlling_now: "Controlling",
    btn_remove_frame: "Remove",
    fleet_manage_hint: "Switch frames from the header menu. Use this list to add, unlock, or remove frames.",
    lbl_dark_theme_switch: "Dark theme",
    btn_theme_light: "Light",
    btn_theme_dark: "Dark",
    title_toggle_theme: "Toggle Dark Theme",
    sec_timeline_heatmap: "Photo Creation Timeline Heat Map",
    heatmap_desc: "Full-spectrum distribution of photos shown in slideshows versus your complete available photo timeline by creation date.",
    stat_hm_span: "Timeline Span",
    stat_hm_dated: "Dated Library",
    stat_hm_shown: "Unique Shown",
    stat_hm_plays: "Total Displays",
    hm_legend_lib: "Available Timeline",
    hm_legend_low: "Shown (Low)",
    hm_legend_med: "Medium",
    hm_legend_high: "High Heat",
    hm_matrix_title: "Year × Month Creation-Date Heat Grid",
    hm_hover_hint: "Tap or hover any timeline bar or calendar cell to inspect creation-date coverage.",
    hm_empty_library: "Waiting for dated photo metadata… Syncing album timeline.",
    hm_bucket_detail_fmt: "{period}: {shown} / {total} photos shown ({pct}%) • {plays} slideshow plays",
    hm_undated_fmt: "{dated} dated ({undated} undated)"
  },
  zh: {
    skip_to_main: "跳至主要内容",
    login_title: "数码相框登录",
    default_pw_hint: "默认密码为 <b>admin</b>，登录后可修改密码。",
    lbl_password: "管理密码",
    ph_password: "请输入密码",
    btn_signin: "登录",
    portal_title: "数码相框控制台",
    btn_signout: "退出登录",
    default_pw_banner: "您当前使用的是默认密码 (<b>admin</b>)。请前往 <b>相框与管理</b> 标签页设置自定义密码。",
    nav_sections_aria: "控制台分区导航",
    nav_control: "遥控",
    nav_display: "设置",
    nav_system: "相框与管理",
    sec_remote: "快捷远程控制",
    stat_album: "相册媒体",
    stat_layout: "拼图布局",
    stat_night: "夜间模式计划",
    stat_display: "显示分辨率",
    btn_wake_sleep: "唤醒 / 休眠",
    btn_wake_now: "立即唤醒屏幕",
    btn_sleep_now: "立即进入休眠",
    btn_prev: "上一页",
    btn_pause: "暂停 / 继续",
    btn_next: "下一页",
    btn_resync: "同步相册",
    btn_demo: "播放内置演示集",
    btn_test_vid: "测试视频拼图",
    sec_recent_stream: "轮播最近拍摄照片",
    btn_recent_5: "最近拍摄 (5 分钟)",
    btn_recent_10: "最近拍摄 (10 分钟)",
    btn_recent_stop: "恢复全部相册",
    recent_active_fmt: "正在优先播放最近 {count} 张照片 • 剩余 {time}",
    recent_refreshing: "正在获取最近拍摄照片...",
    sec_settings: "相册、拼图与定时设置",
    sec_advanced_options: "高级显示与网络选项",
    lbl_album: "Google 相册共享链接（留空或填 'demo' 播放内置演示）",
    ph_album: "https://photos.app.goo.gl/...（留空则播放演示）",
    lbl_album_baidu: "百度网盘共享文件夹链接或口令（留空或填 'demo' 播放内置演示）",
    ph_album_baidu: "https://pan.baidu.com/s/1... 或含 ?pwd=提取码（留空则播放演示）",
    lbl_device_name: "局域网主机名 (.local — 冲突时自动编号)",
    ph_device_name: "photoframe（例如 living-room）",
    lbl_language: "界面语言",
    lbl_layout: "幻灯片 / 拼图样式",
    opt_layout_collage: "智能拼图混排（全部 9 种网格 + 竖屏特写）",
    opt_layout_photo_wall: "Google 照片墙（最多 3 张拍立得相片）",
    opt_layout_single: "仅单张全屏播放",
    opt_layout_trio: "三宫格 Trio（1 横 + 2 竖）",
    opt_layout_classic5: "经典五宫格（1 主图 + 2 竖 + 2 横）",
    opt_layout_mosaic7: "七宫格马赛克（交替分栏 + 底部主图）",
    opt_layout_sidebar9: "九宫格侧边栏（左侧叠排 + 右侧主图）",
    opt_layout_mondrian8: "八宫格蒙德里安（对称几何拼图）",
    opt_layout_323: "八宫格 3-2-3（3 竖 + 2 横 + 3 竖）",
    opt_layout_stack: "双联上下叠排（2 横）",
    opt_layout_triple: "三联上下叠排（3 横）",
    opt_layout_bento: "四宫格便当盒（4 横）",
    lbl_duration: "单页停留时长（秒）",
    lbl_transition: "幻灯片切换过渡效果",
    opt_trans_none: "无过渡（直接切换 — 默认）",
    opt_trans_fade: "柔和淡入淡出 (Crossfade)",
    opt_trans_fade_black: "黑场渐变过渡",
    opt_trans_slide_left: "向左平滑推入",
    opt_trans_slide_right: "向右平滑推入",
    opt_trans_slide_up: "向上平滑推入",
    opt_trans_wipe: "水平擦除展开",
    opt_trans_random: "随机过渡动画组合",
    lbl_videos: "视频播放模式",
    opt_vid_play: "在拼图格子中实时播放视频",
    opt_vid_skip: "跳过所有视频",
    opt_vid_still: "仅显示视频静态封面",
    lbl_max_vid: "最长视频播放时间（秒）",
    lbl_video_audio: "播放视频声音",
    lbl_video_volume: "视频音量",
    lbl_fit: "单张照片缩放模式",
    opt_fit_blur: "完整显示 + 暗色散景背景",
    opt_fit_contain: "完整显示（黑边填充）",
    opt_fit_cover: "居中裁剪铺满全屏",
    lbl_rotate: "屏幕旋转角度",
    opt_rot_270: "270°（竖屏）",
    opt_rot_90: "90°（反向竖屏）",
    opt_rot_0: "0°（标准横屏）",
    opt_rot_180: "180°（反向横屏）",
    lbl_refresh: "相册自动同步间隔（小时）",
    lbl_shuffle: "随机打乱照片与视频顺序",
    lbl_char_anim_enabled: "2D 萌趣小人动画叠加（拼贴与照片墙）",
    lbl_char_anim_styles: "小人角色造型（自动截取照片头像）",
    hint_char_anim_styles: "小人会在拼贴格或拍立得相片边框间探头穿梭跳跃，可自由多选。",
    char_style_chibi: "连帽潮娃",
    char_style_doodle: "简笔涂鸦",
    char_style_astronaut: "太空宇航员",
    char_style_hero: "迷你超人",
    char_style_party: "派对小星",
    lbl_night_enabled: "启用定时夜间休眠模式",
    lbl_night_start: "夜间休眠开始时间",
    lbl_night_end: "早晨自动唤醒时间",
    lbl_timezone: "相框所在时区（夜间计划与时钟）",
    opt_tz_auto: "自动 — 根据相框本地 IP 识别时区",
    opt_tz_auto_detected: "自动 — 相框 IP 所在时区 ({tz})",
    btn_save_settings: "保存并立即应用设置",
    btn_saving_settings: "正在保存并应用...",
    btn_saved_settings: "已保存并生效！",
    sec_security: "安全与修改密码",
    lbl_pw_current: "当前密码",
    lbl_pw_new: "新密码",
    ph_pw_new: "至少 4 个字符",
    lbl_pw_confirm: "确认新密码",
    btn_save_pw: "更新密码",
    sec_system: "系统控制与内存日志",
    btn_refresh_log: "刷新日志",
    btn_exit_app: "退出并关闭相框",
    badge_night: "夜间休眠中",
    badge_paused: "已暂停",
    badge_active: "正在播放",
    stat_items_fmt: "{prefix}{photos} 项媒体 ({videos} 个视频)",
    stat_night_disabled: "已禁用（24 小时常亮）",
    msg_signed_in: "登录成功",
    msg_invalid_pw: "密码错误",
    msg_settings_saved_banner: "设置已于 {time} 保存并实时生效！媒体源：{source} • 布局：{layout} ({duration}秒)",
    msg_source_album: "共享相册 ({album})",
    msg_source_demo: "内置精选演示集",
    msg_pw_mismatch: "两次输入的新密码不一致",
    msg_pw_updated: "密码更新成功！当前登录会话保持有效。",
    confirm_exit_app: "确定要立即退出并关闭相框程序吗？关闭后网页控制中心将离线，需重新启动应用后方可再次访问。",
    confirm_exit_app_all: "确定要立即退出并关闭所有已连接设备上的相框程序吗？关闭后各设备的网页控制中心将离线。",
    btn_cancel: "取消",
    badge_offline: "已关闭离线",
    msg_exited_offline: "相框应用已退出关闭。网页控制中心现已离线，重新启动应用后即可恢复连接。",
    sec_fleet: "局域网已连接相框 (多设备集群)",
    btn_scan_fleet: "扫描局域网",
    btn_add_peer: "添加 IP",
    ph_add_peer: "192.168.86.x 或 photoframe-2.local:8080",
    btn_connect_peer: "连接相框",
    fleet_all_frames: "全部相框 ({count} 台)",
    fleet_all_sub: "同步广播至所有在线相框",
    fleet_this_frame: "当前相框",
    chip_fleet_single: "局域网设备",
    chip_fleet_multi: "{count} 台相框",
    target_controlling_self: "当前控制：{host} ({ip} — 本机相框)",
    target_controlling_peer: "正在远程管理：{host} ({ip})",
    target_controlling_all: "全局广播模式：远程控制与通用设置将同时应用至全部 {count} 台在线相框。",
    fleet_locked_badge: "已锁定",
    fleet_locked_sub: "密码不同 • 点击输入密码解锁",
    fleet_all_sub_locked: "{unlocked} 台已解锁 • {locked} 台已锁定（跳过）",
    target_controlling_all_locked: "全局广播模式：将同时应用至 {unlocked} 台已解锁相框（跳过 {locked} 台已锁定相框）。",
    peer_auth_title: "解锁相框管理",
    peer_auth_desc: "请输入相框 {host} ({ip}) 的管理密码以进行连接与控制。",
    btn_unlock_peer: "解锁连接",
    msg_peer_unlocked: "相框已解锁并连接",
    lbl_pwd: "百度网盘提取码 (pwd)",
    ph_pwd: "4 位提取码（若链接含 ?pwd= 可留空）",
    sec_update: "应用自动更新与 APK 安装",
    lbl_update_url: "APK 更新下载链接（启动时及每 6 小时自动检测）",
    lbl_update_git: "Git 自动更新（启动时及每 6 小时自动拉取 origin/main 并重启服务）",
    lbl_update_broadcast: "向局域网内所有树莓派 (Git) 与 Android TV (OTA APK) 相框推送自动更新",
    btn_check_update: "保存链接并检查更新",
    btn_check_update_git: "立即检查并拉取更新",
    btn_push_update_all: "向所有相框推送更新",
    lbl_apk_upload: "或直接上传并安装本地 .apk 安装包",
    btn_upload_apk: "上传并安装 APK",
    msg_select_apk: "请先选择一个 .apk 安装包文件",
    sec_webframe: "网页端相框浏览器 (/frame)",
    webframe_desc: "在同一局域网内的平板、手机或电脑浏览器中免登录观看实时幻灯片。每台浏览器拥有独立的照片播放顺序。",
    lbl_webframe_switch: "开启或关闭网页端相框",
    lbl_webframe_profile: "画质与设备兼容模式",
    lbl_webframe_url: "网页相框访问地址",
    opt_wf_auto: "自动匹配 — 现代屏幕 1080p 高清，老款平板 768p 标准",
    opt_wf_hd: "1080p 高清 — 全高清画质与全部 9 种拼图布局",
    opt_wf_legacy: "768p 标准 — 老款平板省内存兼容模式",
    btn_wf_turn_on: "启用网页相框",
    btn_wf_turn_off: "关闭网页相框",
    btn_wf_open: "打开 /frame",
    btn_open_webframe: "打开网页相框 (/frame)",
    lbl_weather_city: "天气浮层城市 (/frame)",
    ph_weather_city: "自动定位 或输入如 上海 闵行 / 北京",
    lbl_weather_unit: "温度单位 (/frame)",
    opt_wu_auto: "自动 (中国/国际 °C，美国 °F)",
    opt_wu_c: "°C (摄氏度)",
    opt_wu_f: "°F (华氏度)",
    btn_save_weather: "保存城市",
    lbl_webframe_scale: "时钟与天气卡片尺寸 (/frame)",
    opt_wfs_small: "小号 (0.75× 紧凑)",
    opt_wfs_medium: "中号 (1.0× 标准 — 默认)",
    opt_wfs_large: "大号 (1.35× 特大)",
    lbl_vpn_only_admin: "仅允许 VPN 访问管理后台 (局域网 Wi-Fi 访问 :8080 自动跳转至 /frame 并拦截管理接口)",
    lbl_saved_albums: "已保存的历史连接相册与网盘目录（本地加密存储）",
    saved_albums_empty: "暂无已保存的历史链接。成功连接的相册或网盘分享将自动加密保存在此处。",
    btn_use_saved_album: "切换",
    badge_saved_active: "当前使用",
    lbl_active_albums: "当前播放 ({count})",
    btn_add_album: "+ 添加相册",
    btn_add_saved_album: "+ 添加",
    badge_multi_active: "已启用 {count} 个相册",
    msg_album_added: "已添加相册（当前共 {count} 个）",
    msg_album_removed: "已移除相册（当前共 {count} 个）",
    msg_same_service_only: "此相框仅支持同一服务（{service}），不能混用 Google Photos 和百度网盘。",
    msg_enter_album_url: "请先输入相册或网盘共享链接。",
    broadcast_settings_note: "群控广播模式：当前仅显示可同步广播的通用设置。如需修改相册链接、主机名、屏幕旋转或 APK 更新，请选择单个相框。",
    broadcast_pw_note: "全局广播模式：群控全部相框时不支持修改密码。请在上方选择单个相框以更新其管理密码。",
    lbl_frame_picker: "当前控制的相框",
    opt_manage_frames: "管理相框…",
    broadcast_admin_note: "全局广播模式：网页相框、应用更新和退出均为单个相框的功能。请在顶部选择单个相框后使用。",
    btn_control_frame: "控制",
    badge_controlling_now: "正在控制",
    btn_remove_frame: "移除",
    fleet_manage_hint: "请通过顶部菜单切换相框。此列表用于添加、解锁或移除相框。",
    lbl_dark_theme_switch: "深色主题",
    btn_theme_light: "浅色",
    btn_theme_dark: "深色",
    title_toggle_theme: "切换深色主题",
    sec_timeline_heatmap: "照片拍摄时间轴热力图",
    heatmap_desc: "按照片创建/拍摄日期展示幻灯片已播放照片在完整相册时间轴上的全谱系分布。",
    stat_hm_span: "时间轴跨度",
    stat_hm_dated: "含日期媒体",
    stat_hm_shown: "已展示照片",
    stat_hm_plays: "累计展示次数",
    hm_legend_lib: "相册时间轴总量",
    hm_legend_low: "已播放 (低频)",
    hm_legend_med: "中频",
    hm_legend_high: "高频热力",
    hm_matrix_title: "年份 × 月份 拍摄日期热力网格",
    hm_hover_hint: "点击或悬停任意时间柱或月份方格，查看该时段的展示覆盖率。",
    hm_empty_library: "正在索引照片拍摄日期元数据…",
    hm_bucket_detail_fmt: "{period}：已展示 {shown} / {total} 张 ({pct}%) • 累计播放 {plays} 次",
    hm_undated_fmt: "{dated} 张含日期（{undated} 张无日期）"
  },
  ja: {
    skip_to_main: "メインコンテンツへスキップ",
    login_title: "フォトフレーム ログイン",
    default_pw_hint: "初期パスワードは <b>admin</b> です。ログイン後に変更できます。",
    lbl_password: "パスワード",
    ph_password: "パスワードを入力",
    btn_signin: "ログイン",
    portal_title: "フォトフレーム管理",
    btn_signout: "ログアウト",
    default_pw_banner: "現在初期パスワード (<b>admin</b>) を使用しています。<b>フレームと管理</b>タブから変更してください。",
    nav_sections_aria: "セクション切り替え",
    nav_control: "リモコン",
    nav_display: "設定",
    nav_system: "フレームと管理",
    sec_remote: "クイックリモコン操作",
    stat_album: "アルバムメディア",
    stat_layout: "レイアウトモード",
    stat_night: "ナイトモード予定",
    stat_display: "ディスプレイ",
    btn_wake_sleep: "起動 / スリープ",
    btn_wake_now: "画面をオンにする",
    btn_sleep_now: "画面をスリープ",
    btn_prev: "前へ",
    btn_pause: "一時停止 / 再開",
    btn_next: "次のスライド",
    btn_resync: "アルバム同期",
    btn_demo: "デモショーケース再生",
    btn_test_vid: "動画タイルをテスト",
    sec_recent_stream: "最近の写真を優先再生",
    btn_recent_5: "最新 (5分)",
    btn_recent_10: "最新 (10分)",
    btn_recent_stop: "通常再生に戻す",
    recent_active_fmt: "最新 {count} 件を再生中 • 残り {time}",
    recent_refreshing: "最新の写真を確認中...",
    sec_settings: "アルバム・コラージュ・予定設定",
    sec_advanced_options: "高度な表示・ネットワーク設定",
    lbl_album: "Google フォト共有アルバム URL（空欄または 'demo' で内蔵デモ再生）",
    ph_album: "https://photos.app.goo.gl/...（空欄でデモ再生）",
    lbl_album_baidu: "Baidu Pan 共有フォルダ URL（空欄または 'demo' で内蔵デモ再生）",
    ph_album_baidu: "https://pan.baidu.com/s/1... または ?pwd=xxxx（空欄でデモ再生）",
    lbl_device_name: "デバイスホスト名 (.local — 重複時は自動採番)",
    ph_device_name: "photoframe（例: living-room）",
    lbl_language: "表示言語",
    lbl_layout: "レイアウト / コラージュ",
    opt_layout_collage: "コラージュミックス（全9種グリッド + 縦画面シングル）",
    opt_layout_photo_wall: "Google フォトウォール（最大3枚プリント）",
    opt_layout_single: "シングル全画面のみ",
    opt_layout_trio: "Grid Trio（横1 + 縦2）",
    opt_layout_classic5: "Grid Classic 5（メイン1 + 縦2 + 横2）",
    opt_layout_mosaic7: "Grid Mosaic 7（分割 + フィーチャー）",
    opt_layout_sidebar9: "Grid Sidebar 9（左スタック + 右メイン）",
    opt_layout_mondrian8: "Grid Mondrian 8（対称モザイク）",
    opt_layout_323: "Grid 3-2-3（縦3 + 横2 + 縦3）",
    opt_layout_stack: "Stack 2（横2枚上下）",
    opt_layout_triple: "Stack 3（横3枚上下）",
    opt_layout_bento: "Bento 4（横4枚グリッド）",
    lbl_duration: "スライド表示時間（秒）",
    lbl_transition: "スライド切り替え効果",
    opt_trans_none: "なし（即時切り替え — デフォルト）",
    opt_trans_fade: "クロスフェード",
    opt_trans_fade_black: "ブラックフェード",
    opt_trans_slide_left: "左へスライド",
    opt_trans_slide_right: "右へスライド",
    opt_trans_slide_up: "上へスライド",
    opt_trans_wipe: "水平ワイプ切り替え",
    opt_trans_random: "ランダム切り替えミックス",
    lbl_videos: "動画再生モード",
    opt_vid_play: "タイル内でライブ動画再生",
    opt_vid_skip: "動画をスキップ",
    opt_vid_still: "静止画サムネイルのみ表示",
    lbl_max_vid: "最大動画再生時間（秒）",
    lbl_video_audio: "動画の音声を再生",
    lbl_video_volume: "動画の音量",
    lbl_fit: "シングル写真のフィットモード",
    opt_fit_blur: "ダークボケ背景 + 全体表示",
    opt_fit_contain: "黒帯付き全体表示",
    opt_fit_cover: "中央クロップ全画面",
    lbl_rotate: "画面の回転",
    opt_rot_270: "270°（縦向き）",
    opt_rot_90: "90°（縦向き反転）",
    opt_rot_0: "0°（横向き）",
    opt_rot_180: "180°（横向き反転）",
    lbl_refresh: "アルバム自動同期間隔（時間）",
    lbl_shuffle: "写真と動画をランダムにシャッフル",
    lbl_char_anim_enabled: "2Dキャラクターアニメーション（コラージュ＆ウォール）",
    lbl_char_anim_styles: "キャラクタースタイル（写真の顔切り抜き）",
    hint_char_anim_styles: "写真の枠からひょっこり顔を出してタイル間をジャンプします。",
    char_style_chibi: "ちびフーディ",
    char_style_doodle: "らくがき風",
    char_style_astronaut: "宇宙飛行士",
    char_style_hero: "ミニヒーロー",
    char_style_party: "パーティーハット",
    lbl_night_enabled: "スケジュールされたナイトモードを有効化",
    lbl_night_start: "ナイトモード開始（スリープ）",
    lbl_night_end: "ナイトモード終了（ウェイク）",
    lbl_timezone: "フレームのタイムゾーン（ナイトモード予定・時計）",
    opt_tz_auto: "自動 — フレームのIP位置情報から判別",
    opt_tz_auto_detected: "自動 — フレームのIP位置情報 ({tz})",
    btn_save_settings: "設定を保存して適用",
    btn_saving_settings: "保存して適用中...",
    btn_saved_settings: "保存・適用完了！",
    sec_security: "セキュリティとパスワード変更",
    lbl_pw_current: "現在のパスワード",
    lbl_pw_new: "新しいパスワード",
    ph_pw_new: "4文字以上",
    lbl_pw_confirm: "新しいパスワード（確認）",
    btn_save_pw: "パスワードを更新",
    sec_system: "システム管理 & RAMログ",
    btn_refresh_log: "ログ更新",
    btn_exit_app: "フォトフレームを終了",
    badge_night: "ナイトモード（スリープ中）",
    badge_paused: "一時停止中",
    badge_active: "再生中",
    stat_items_fmt: "{prefix}{photos} 件 ({videos} 動画)",
    stat_night_disabled: "無効（24時間オン）",
    msg_signed_in: "ログインしました",
    msg_invalid_pw: "パスワードが正しくありません",
    msg_settings_saved_banner: "{time} に設定を保存・即時適用しました！ソース: {source} • レイアウト: {layout} ({duration}秒)",
    msg_source_album: "共有アルバム ({album})",
    msg_source_demo: "内蔵デモショーケースパック",
    msg_pw_mismatch: "新しいパスワードが一致しません",
    msg_pw_updated: "パスワードを更新しました！セッションは維持されます。",
    confirm_exit_app: "フォトフレームアプリを今すぐ終了して閉じますか？アプリを再起動するまでWeb管理画面はオフラインになります。",
    confirm_exit_app_all: "接続されているすべてのフレームでフォトフレームアプリを終了しますか？再起動するまでWeb管理画面はオフラインになります。",
    btn_cancel: "キャンセル",
    badge_offline: "オフライン（終了済）",
    msg_exited_offline: "フォトフレームを終了しました。アプリを再起動するまでWeb管理画面はオフラインになります。",
    sec_fleet: "接続済みフォトフレーム (LAN管理)",
    btn_scan_fleet: "LANスキャン",
    btn_add_peer: "IP追加",
    ph_add_peer: "192.168.86.x または photoframe-2.local:8080",
    btn_connect_peer: "接続",
    fleet_all_frames: "すべてのフレーム ({count})",
    fleet_all_sub: "オンラインの全フレームに一括適用",
    fleet_this_frame: "このフレーム",
    chip_fleet_single: "LAN デバイス",
    chip_fleet_multi: "{count} 台",
    target_controlling_self: "操作中: {host} ({ip} — このフレーム)",
    target_controlling_peer: "リモート操作中: {host} ({ip})",
    target_controlling_all: "一括配信モード: 操作と共通設定が全 {count} 台に同時適用されます。",
    fleet_locked_badge: "ロック中",
    fleet_locked_sub: "別パスワード • タップして解除",
    fleet_all_sub_locked: "{unlocked} 台解除済み • {locked} 台ロック中（スキップ）",
    target_controlling_all_locked: "一括配信モード: 解除済み {unlocked} 台に適用されます（ロック中 {locked} 台をスキップ）。",
    peer_auth_title: "フォトフレームのロック解除",
    peer_auth_desc: "{host} ({ip}) を管理するには、このフレームの管理者パスワードを入力してください。",
    btn_unlock_peer: "ロック解除",
    msg_peer_unlocked: "ロックを解除して接続しました",
    lbl_pwd: "Baidu Pan 抽出コード (pwd)",
    ph_pwd: "4文字コード（URLに ?pwd= がある場合は省略可）",
    sec_update: "アプリ自動更新 & APK インストーラー",
    lbl_update_url: "APK 更新ダウンロードリンク",
    lbl_update_git: "Git 自動更新（起動時および6時間ごとに origin/main を取得して再起動）",
    lbl_update_broadcast: "接続されているすべての Raspberry Pi (Git) と Android TV (OTA APK) フレームに更新を一括配信",
    btn_check_update: "リンクを保存して更新確認",
    btn_check_update_git: "今すぐ更新を確認・適用",
    btn_push_update_all: "すべてのフレームに更新を配信",
    lbl_apk_upload: "または .apk ファイルを直接アップロードしてインストール",
    btn_upload_apk: "APK をアップロードしてインストール",
    msg_select_apk: "先に .apk ファイルを選択してください",
    sec_webframe: "Web スライドショービューア (/frame)",
    webframe_desc: "同じ Wi-Fi 上のブラウザでログイン不要でスライドショーを表示します。ブラウザごとに独立した再生順でアルバムを共有します。",
    lbl_webframe_switch: "Web スライドショービューアの切り替え",
    lbl_webframe_profile: "画質・デバイスプロファイル",
    lbl_webframe_url: "Web ビューアのアドレス",
    opt_wf_auto: "自動 — スマートマッチ（最新は 1080p HD、旧型タブレットは 768p）",
    opt_wf_hd: "1080p HD — フル解像度・全9種コラージュ",
    opt_wf_legacy: "768p 標準 — 旧型タブレット向け省メモリモード",
    btn_wf_turn_on: "Web ビューアを有効化",
    btn_wf_turn_off: "Web ビューアを無効化",
    btn_wf_open: "/frame を開く",
    btn_open_webframe: "Web ビューアを開く (/frame)",
    lbl_weather_city: "天気オーバーレイの都市 (/frame)",
    ph_weather_city: "自動（IP位置情報）または都市名（例：東京 / 上海 闵行）",
    lbl_weather_unit: "温度単位 (/frame)",
    opt_wu_auto: "自動（°C / °F）",
    opt_wu_c: "°C（摂氏）",
    opt_wu_f: "°F（華氏）",
    btn_save_weather: "都市を保存",
    lbl_webframe_scale: "時計・天気タイルのサイズ (/frame)",
    opt_wfs_small: "小 (0.75× コンパクト)",
    opt_wfs_medium: "中 (1.0× 標準 — デフォルト)",
    opt_wfs_large: "大 (1.35× 特大)",
    lbl_vpn_only_admin: "VPN のみ管理画面を許可（Wi-Fi からの :8080 アクセスを /frame に転送し管理 API を遮断）",
    lbl_saved_albums: "保存済みの接続アルバム・フォルダ（ローカル暗号化保存）",
    saved_albums_empty: "保存されたリンクはまだありません。接続に成功したアルバムやフォルダは自動的に暗号化されて保存されます。",
    btn_use_saved_album: "切替",
    badge_saved_active: "使用中",
    lbl_active_albums: "再生中のアルバム ({count})",
    btn_add_album: "+ アルバム追加",
    btn_add_saved_album: "+ 追加",
    badge_multi_active: "{count} 件のアルバムが有効",
    msg_album_added: "アルバムを追加しました（有効 {count} 件）",
    msg_album_removed: "アルバムを削除しました（有効 {count} 件）",
    msg_same_service_only: "このフレームは {service} リンクのみ対応しています（Google フォトと Baidu ネットディスクの混在不可）。",
    msg_enter_album_url: "先に共有アルバム URL を入力してください。",
    broadcast_settings_note: "一括配信モード：すべてのフレームに適用できる共通設定のみ表示しています。個別の設定変更は上でフレームを選択してください。",
    broadcast_pw_note: "一括配信モード：全フレーム一括管理中はパスワードを変更できません。上のリストから個別のフレームを選択してください。",
    lbl_frame_picker: "操作中のフレーム",
    opt_manage_frames: "フレームを管理…",
    broadcast_admin_note: "一括配信モード：Web ビューア、アプリ更新、終了は個別フレーム用の操作です。上部でフレームを選択してください。",
    btn_control_frame: "操作する",
    badge_controlling_now: "操作中",
    btn_remove_frame: "削除",
    fleet_manage_hint: "フレームの切り替えは上部のメニューから行います。この一覧ではフレームの追加・ロック解除・削除ができます。",
    lbl_dark_theme_switch: "ダークテーマ",
    btn_theme_light: "ライト",
    btn_theme_dark: "ダーク",
    title_toggle_theme: "ダークテーマを切り替え",
    sec_timeline_heatmap: "撮影日タイムライン・ヒートマップ",
    heatmap_desc: "アルバム全体の撮影日タイムラインに対するスライドショー表示済み写真の分布ヒートマップです。",
    stat_hm_span: "タイムライン期間",
    stat_hm_dated: "日付ありメディア",
    stat_hm_shown: "表示済み枚数",
    stat_hm_plays: "累計表示回数",
    hm_legend_lib: "全体枚数",
    hm_legend_low: "表示済 (低)",
    hm_legend_med: "中",
    hm_legend_high: "高ヒート",
    hm_matrix_title: "年 × 月 撮影日ヒートグリッド",
    hm_hover_hint: "バーまたは月セルをタップ/ホバーすると期間ごとの表示率を確認できます。",
    hm_empty_library: "撮影日メタデータを読み込み中…",
    hm_bucket_detail_fmt: "{period}: {shown} / {total} 枚表示 ({pct}%) • 再生 {plays} 回",
    hm_undated_fmt: "{dated} 件 ({undated} 件日付なし)"
  },
  ko: {
    skip_to_main: "본문으로 바로가기",
    login_title: "디지털 액자 로그인",
    default_pw_hint: "기본 비밀번호는 <b>admin</b>입니다. 로그인 후 변경할 수 있습니다.",
    lbl_password: "비밀번호",
    ph_password: "비밀번호 입력",
    btn_signin: "로그인",
    portal_title: "디지털 액자 제어 포털",
    btn_signout: "로그아웃",
    default_pw_banner: "현재 기본 비밀번호(<b>admin</b>)를 사용 중입니다. <b>액자·관리</b> 탭에서 새 비밀번호를 설정하세요.",
    nav_sections_aria: "섹션 탐색",
    nav_control: "리모컨",
    nav_display: "설정",
    nav_system: "액자·관리",
    sec_remote: "빠른 원격 제어",
    stat_album: "앨범 미디어",
    stat_layout: "레이아웃 모드",
    stat_night: "야간 모드 일정",
    stat_display: "디스플레이",
    btn_wake_sleep: "화면 켜기 / 절전",
    btn_wake_now: "지금 화면 깨우기",
    btn_sleep_now: "절전 모드로 전환",
    btn_prev: "이전",
    btn_pause: "일시정지 / 재생",
    btn_next: "다음 슬라이드",
    btn_resync: "앨범 동기화",
    btn_demo: "데모 쇼케이스 재생",
    btn_test_vid: "비디오 타일 테스트",
    sec_recent_stream: "최근 촬영 사진 우선 재생",
    btn_recent_5: "최근 사진 (5분)",
    btn_recent_10: "최근 사진 (10분)",
    btn_recent_stop: "일반 재생으로 복귀",
    recent_active_fmt: "최신 {count}개 재생 중 • 남은 시간 {time}",
    recent_refreshing: "최신 사진을 확인하는 중...",
    sec_settings: "앨범, 콜라주 및 일정 설정",
    sec_advanced_options: "고급 화면 및 네트워크 옵션",
    lbl_album: "Google 포토 공유 앨범 URL (비워두거나 'demo' 입력 시 데모 팩 재생)",
    ph_album: "https://photos.app.goo.gl/... (비워두면 데모 재생)",
    lbl_album_baidu: "바이두 클라우드(Baidu Pan) 공유 폴더 URL (비워두거나 'demo' 입력 시 데모 팩 재생)",
    ph_album_baidu: "https://pan.baidu.com/s/1... 또는 ?pwd=xxxx (비워두면 데모 재생)",
    lbl_device_name: "기기 호스트 이름 (.local — 충돌 시 자동 번호 부여)",
    ph_device_name: "photoframe (예: living-room)",
    lbl_language: "언어",
    lbl_layout: "레이아웃 / 콜라주 스타일",
    opt_layout_collage: "콜라주 믹스 (9개 그리드 전체 + 세로 전체화면)",
    opt_layout_photo_wall: "Google 포토 월 (최대 3장 인화 사진)",
    opt_layout_single: "단일 전체화면만 표시",
    opt_layout_trio: "Grid Trio (가로 1 + 세로 2)",
    opt_layout_classic5: "Grid Classic 5 (메인 1 + 세로 2 + 가로 2)",
    opt_layout_mosaic7: "Grid Mosaic 7 (교차 분할 + 피처)",
    opt_layout_sidebar9: "Grid Sidebar 9 (좌측 스택 + 우측 피처)",
    opt_layout_mondrian8: "Grid Mondrian 8 (대칭 모자이크)",
    opt_layout_323: "Grid 3-2-3 (세로 3 + 가로 2 + 세로 3)",
    opt_layout_stack: "Stack 2 (가로 2장 상하 배치)",
    opt_layout_triple: "Stack 3 (가로 3장 상하 배치)",
    opt_layout_bento: "Bento 4 (가로 4장 그리드)",
    lbl_duration: "슬라이드 전환 시간 (초)",
    lbl_transition: "슬라이드 전환 효과",
    opt_trans_none: "없음 (즉시 전환 — 기본값)",
    opt_trans_fade: "크로스페이드",
    opt_trans_fade_black: "블랙 페이드 전환",
    opt_trans_slide_left: "왼쪽으로 슬라이드",
    opt_trans_slide_right: "오른쪽으로 슬라이드",
    opt_trans_slide_up: "위로 슬라이드",
    opt_trans_wipe: "수평 와이프 전환",
    opt_trans_random: "랜덤 전환 효과 믹스",
    lbl_videos: "동영상 재생 모드",
    opt_vid_play: "타일 내 실시간 동영상 재생",
    opt_vid_skip: "동영상 건너뛰기",
    opt_vid_still: "정지 썸네일만 표시",
    lbl_max_vid: "최대 동영상 재생 시간 (초)",
    lbl_video_audio: "동영상 오디오 재생",
    lbl_video_volume: "동영상 음량",
    lbl_fit: "단일 사진 맞춤 모드",
    opt_fit_blur: "다크 보케 배경 위 전체 표시",
    opt_fit_contain: "검은 여백과 함께 전체 표시",
    opt_fit_cover: "중앙 크롭 전체화면",
    lbl_rotate: "화면 회전",
    opt_rot_270: "270° (세로 모드)",
    opt_rot_90: "90° (세로 모드 반전)",
    opt_rot_0: "0° (가로 모드)",
    opt_rot_180: "180° (가로 모드 반전)",
    lbl_refresh: "앨범 자동 동기화 주기 (시간)",
    lbl_shuffle: "사진 및 동영상 무작위 셔플",
    lbl_char_anim_enabled: "2D 캐릭터 애니메이션 오버레이 (콜라주 및 월)",
    lbl_char_anim_styles: "캐릭터 스타일 (사진 얼굴 크롭)",
    hint_char_anim_styles: "콜라주 및 포토 월 테두리 사이를 캐릭터가 넘나들며 통통 뜁니다.",
    char_style_chibi: "치비 후디",
    char_style_doodle: "스케치 두들",
    char_style_astronaut: "우주 탐험가",
    char_style_hero: "미니 슈퍼히어로",
    char_style_party: "파티 버디",
    lbl_night_enabled: "예약된 야간 절전 모드 사용",
    lbl_night_start: "야간 모드 시작 (절전)",
    lbl_night_end: "야간 모드 종료 (기상)",
    lbl_timezone: "액자 시간대 (야간 모드 일정 및 시계)",
    opt_tz_auto: "자동 — 액자 IP 위치 기반으로 시간대 감지",
    opt_tz_auto_detected: "자동 — 액자 IP 위치 시간대 ({tz})",
    btn_save_settings: "설정 저장 및 즉시 적용",
    btn_saving_settings: "저장 및 적용 중...",
    btn_saved_settings: "저장 및 적용 완료!",
    sec_security: "보안 및 비밀번호 변경",
    lbl_pw_current: "현재 비밀번호",
    lbl_pw_new: "새 비밀번호",
    ph_pw_new: "최소 4자 이상",
    lbl_pw_confirm: "새 비밀번호 확인",
    btn_save_pw: "비밀번호 업데이트",
    sec_system: "시스템 제어 및 RAM 로그",
    btn_refresh_log: "로그 새로고침",
    btn_exit_app: "포토 프레임 종료",
    badge_night: "야간 모드 (절전 중)",
    badge_paused: "일시정지됨",
    badge_active: "재생 중",
    stat_items_fmt: "{prefix}{photos}개 항목 (동영상 {videos}개)",
    stat_night_disabled: "비활성화됨 (24시간 켜짐)",
    msg_signed_in: "로그인되었습니다",
    msg_invalid_pw: "비밀번호가 올바르지 않습니다",
    msg_settings_saved_banner: "{time}에 설정이 저장 및 적용되었습니다! 소스: {source} • 레이아웃: {layout} ({duration}초)",
    msg_source_album: "공유 앨범 ({album})",
    msg_source_demo: "내장 데모 쇼케이스 팩",
    msg_pw_mismatch: "새 비밀번호가 일치하지 않습니다",
    msg_pw_updated: "비밀번호가 성공적으로 변경되었습니다!",
    confirm_exit_app: "지금 포토 프레임 앱을 종료하고 닫으시겠습니까? 앱을 다시 시작할 때까지 웹 제어 포털이 오프라인 상태가 됩니다.",
    confirm_exit_app_all: "연결된 모든 액자에서 포토 프레임 앱을 종료하시겠습니까? 다시 시작할 때까지 웹 제어 포털이 오프라인 상태가 됩니다.",
    btn_cancel: "취소",
    badge_offline: "오프라인 (종료됨)",
    msg_exited_offline: "포토 프레임 앱이 종료되었습니다. 앱을 다시 시작할 때까지 웹 제어 포털이 오프라인 상태로 유지됩니다.",
    sec_fleet: "연결된 디지털 액자 (LAN 관리)",
    btn_scan_fleet: "LAN 스캔",
    btn_add_peer: "IP 추가",
    ph_add_peer: "192.168.86.x 또는 photoframe-2.local:8080",
    btn_connect_peer: "연결",
    fleet_all_frames: "모든 액자 ({count})",
    fleet_all_sub: "온라인 액자 전체에 동시 적용",
    fleet_this_frame: "현재 액자",
    chip_fleet_single: "LAN 액자",
    chip_fleet_multi: "{count}대 액자",
    target_controlling_self: "제어 중: {host} ({ip} — 현재 액자)",
    target_controlling_peer: "원격 액자 제어 중: {host} ({ip})",
    target_controlling_all: "전체 브로드캐스트 모드: 원격 제어 및 공통 설정이 {count}대 액자 전체에 동시에 적용됩니다.",
    fleet_locked_badge: "잠김",
    fleet_locked_sub: "다른 비밀번호 • 탭하여 잠금 해제",
    fleet_all_sub_locked: "{unlocked}대 잠금 해제 • {locked}대 잠김(건너뜀)",
    target_controlling_all_locked: "전체 브로드캐스트 모드: 잠금 해제된 {unlocked}대 액자에 적용됩니다(잠김 {locked}대 건너뜀).",
    peer_auth_title: "액자 잠금 해제",
    peer_auth_desc: "{host} ({ip}) 액자를 관리하려면 해당 액자의 관리자 비밀번호를 입력하세요.",
    btn_unlock_peer: "잠금 해제",
    msg_peer_unlocked: "액자 잠금이 해제되어 연결되었습니다",
    lbl_pwd: "Baidu Pan 추출 코드 (pwd)",
    ph_pwd: "4자리 코드 (URL에 ?pwd= 포함 시 생략 가능)",
    sec_update: "앱 자동 업데이트 및 APK 설치",
    lbl_update_url: "APK 업데이트 다운로드 링크",
    lbl_update_git: "Git 자동 업데이트 (시작 시 및 6시간마다 origin/main 가져오기 및 재시작)",
    lbl_update_broadcast: "연결된 모든 Raspberry Pi (Git) 및 Android TV (OTA APK) 액자에 업데이트 일괄 푸시",
    btn_check_update: "링크 저장 및 업데이트 확인",
    btn_check_update_git: "지금 업데이트 확인 및 적용",
    btn_push_update_all: "모든 액자에 업데이트 푸시",
    lbl_apk_upload: "또는 브라우저에서 .apk 파일을 직접 업로드하여 설치",
    btn_upload_apk: "APK 업로드 및 설치",
    msg_select_apk: "먼저 .apk 파일을 선택하세요",
    sec_webframe: "웹 슬라이드쇼 뷰어 (/frame)",
    webframe_desc: "동일한 Wi-Fi의 브라우저에서 로그인 없이 실시간 슬라이드쇼를 감상하세요. 브라우저별로 독립된 사진 순서를 사용합니다.",
    lbl_webframe_switch: "웹 슬라이드쇼 뷰어 켜기/끄기",
    lbl_webframe_profile: "화질 및 기기 프로필",
    lbl_webframe_url: "웹 뷰어 주소",
    opt_wf_auto: "자동 — 스마트 매치 (최신 화면 1080p HD, 구형 태블릿 768p)",
    opt_wf_hd: "1080p HD — 전체 해상도 및 9가지 콜라주",
    opt_wf_legacy: "768p 표준 — 구형 태블릿용 메모리 절약 모드",
    btn_wf_turn_on: "웹 뷰어 켜기",
    btn_wf_turn_off: "웹 뷰어 끄기",
    btn_wf_open: "/frame 열기",
    btn_open_webframe: "웹 뷰어 열기 (/frame)",
    lbl_weather_city: "날씨 오버레이 도시 (/frame)",
    ph_weather_city: "자동(IP 위치) 또는 도시 이름 (예: 서울 / 上海 闵行)",
    lbl_weather_unit: "온도 단위 (/frame)",
    opt_wu_auto: "자동 (°C / °F)",
    opt_wu_c: "°C (섭씨)",
    opt_wu_f: "°F (화씨)",
    btn_save_weather: "도시 저장",
    lbl_webframe_scale: "시계 및 날씨 타일 크기 (/frame)",
    opt_wfs_small: "작게 (0.75× 콤팩트)",
    opt_wfs_medium: "보통 (1.0× 표준 — 기본값)",
    opt_wfs_large: "크게 (1.35× 특대)",
    lbl_vpn_only_admin: "VPN 전용 관리자 접속 (로컬 Wi-Fi의 :8080 접속을 /frame으로 리디렉션하고 관리자 API 차단)",
    lbl_saved_albums: "저장된 연결 앨범 및 폴더 (로컬 암호화 저장)",
    saved_albums_empty: "저장된 링크가 없습니다. 성공적으로 연결된 앨범 및 폴더가 자동으로 암호화되어 저장됩니다.",
    btn_use_saved_album: "전환",
    badge_saved_active: "사용 중",
    lbl_active_albums: "재생 중인 앨범 ({count})",
    btn_add_album: "+ 앨범 추가",
    btn_add_saved_album: "+ 추가",
    badge_multi_active: "{count}개 앨범 활성",
    msg_album_added: "앨범이 추가되었습니다 (활성 {count}개)",
    msg_album_removed: "앨범이 제거되었습니다 (활성 {count}개)",
    msg_same_service_only: "이 액자는 {service} 링크만 지원합니다 (Google 포토와 바이두 클라우드 혼합 불가).",
    msg_enter_album_url: "먼저 공유 앨범 URL을 입력하세요.",
    broadcast_settings_note: "전체 브로드캐스트 모드: 모든 액자에 적용 가능한 공통 설정만 표시됩니다. 개별 설정은 위에서 액자를 선택하세요.",
    broadcast_pw_note: "전체 브로드캐스트 모드: 모든 액자를 동시 제어할 때는 비밀번호를 변경할 수 없습니다. 위에서 개별 액자를 선택하세요.",
    lbl_frame_picker: "제어 중인 액자",
    opt_manage_frames: "액자 관리…",
    broadcast_admin_note: "전체 브로드캐스트 모드: 웹 뷰어, 앱 업데이트, 종료는 개별 액자 기능입니다. 상단에서 액자를 선택하세요.",
    btn_control_frame: "제어",
    badge_controlling_now: "제어 중",
    btn_remove_frame: "삭제",
    fleet_manage_hint: "액자 전환은 상단 메뉴에서 합니다. 이 목록에서는 액자를 추가, 잠금 해제 또는 삭제할 수 있습니다.",
    lbl_dark_theme_switch: "다크 테마",
    btn_theme_light: "라이트",
    btn_theme_dark: "다크",
    title_toggle_theme: "다크 테마 전환",
    sec_timeline_heatmap: "사진 촬영일 타임라인 히트맵",
    heatmap_desc: "전체 사진 타임라인 대비 슬라이드쇼에 표시된 사진의 생성일 분포 히트맵입니다.",
    stat_hm_span: "타임라인 기간",
    stat_hm_dated: "날짜 보유 미디어",
    stat_hm_shown: "표시된 사진",
    stat_hm_plays: "누적 재생 횟수",
    hm_legend_lib: "전체 타임라인",
    hm_legend_low: "표시됨 (낮음)",
    hm_legend_med: "보통",
    hm_legend_high: "높은 빈도",
    hm_matrix_title: "연도 × 월 촬영일 히트 그리드",
    hm_hover_hint: "타임라인 막대나 월별 셀을 탭하거나 마우스를 올려 기간별 표시 현황을 확인하세요.",
    hm_empty_library: "사진 촬영일 메타데이터를 불러오는 중…",
    hm_bucket_detail_fmt: "{period}: {shown} / {total}장 표시됨 ({pct}%) • 총 {plays}회 재생",
    hm_undated_fmt: "{dated}장 ({undated}장 날짜 없음)"
  },
  es: {
    skip_to_main: "Ir al contenido principal",
    login_title: "Acceso al Marco Digital",
    default_pw_hint: "La contraseña predeterminada es <b>admin</b>. Puedes cambiarla después de iniciar sesión.",
    lbl_password: "Contraseña",
    ph_password: "Ingresa la contraseña",
    btn_signin: "Iniciar Sesión",
    portal_title: "Portal del Marco Digital",
    btn_signout: "Cerrar Sesión",
    default_pw_banner: "Usas la contraseña predeterminada (<b>admin</b>). Ve a la pestaña <b>Marcos y Admin</b> para cambiarla.",
    nav_sections_aria: "Secciones de control",
    nav_control: "Mando",
    nav_display: "Ajustes",
    nav_system: "Marcos y Admin",
    sec_remote: "Controles Remotos Rápidos",
    stat_album: "Multimedia del Álbum",
    stat_layout: "Modo de Diseño",
    stat_night: "Horario Nocturno",
    stat_display: "Pantalla",
    btn_wake_sleep: "Despertar / Dormir",
    btn_wake_now: "Despertar Pantalla",
    btn_sleep_now: "Suspender Pantalla",
    btn_prev: "Anterior",
    btn_pause: "Pausar / Reanudar",
    btn_next: "Siguiente",
    btn_resync: "Sincronizar Álbum",
    btn_demo: "Reproducir Demo",
    btn_test_vid: "Probar Videos",
    sec_recent_stream: "Mostrar fotos recientes",
    btn_recent_5: "Recientes (5 min)",
    btn_recent_10: "Recientes (10 min)",
    btn_recent_stop: "Detener recientes",
    recent_active_fmt: "Mostrando {count} recientes • queda {time}",
    recent_refreshing: "Buscando fotos nuevas...",
    sec_settings: "Álbum, Collage y Horario",
    sec_advanced_options: "Opciones Avanzadas de Pantalla y Red",
    lbl_album: "URL del Álbum Compartido de Google Photos (dejar vacío o 'demo' para el paquete Demo)",
    ph_album: "https://photos.app.goo.gl/... (o vacío para Demo)",
    lbl_album_baidu: "URL de Carpeta Compartida de Baidu Pan (dejar vacío o 'demo' para el paquete Demo)",
    ph_album_baidu: "https://pan.baidu.com/s/1... o ?pwd=xxxx (o vacío para Demo)",
    lbl_device_name: "Nombre de Host (.local — numeración automática si hay conflicto)",
    ph_device_name: "photoframe (ej. sala-estar)",
    lbl_language: "Idioma",
    lbl_layout: "Estilo de Diseño / Collage",
    opt_layout_collage: "Mezcla de Collages (9 Cuadrículas + Verticales)",
    opt_layout_photo_wall: "Muro de Fotos Google (Máx. 3 Fotos)",
    opt_layout_single: "Solo Pantalla Completa Individual",
    opt_layout_trio: "Grid Trio (1 Horizontal + 2 Verticales)",
    opt_layout_classic5: "Grid Classic 5 (1 Principal + 2V + 2H)",
    opt_layout_mosaic7: "Grid Mosaic 7 (Divisiones Alternas + Principal)",
    opt_layout_sidebar9: "Grid Sidebar 9 (Columna Izquierda + Derecha)",
    opt_layout_mondrian8: "Grid Mondrian 8 (Mosaico Simétrico)",
    opt_layout_323: "Grid 3-2-3 (3V + 2H + 3V)",
    opt_layout_stack: "Stack 2 (2 Horizontales)",
    opt_layout_triple: "Stack 3 (3 Horizontales)",
    opt_layout_bento: "Bento 4 (4 Horizontales)",
    lbl_duration: "Duración de Diapositiva (segundos)",
    lbl_transition: "Transición de Diapositiva",
    opt_trans_none: "Ninguna (Corte Instantáneo — Predeterminado)",
    opt_trans_fade: "Fundido Cruzado",
    opt_trans_fade_black: "Fundido a Negro",
    opt_trans_slide_left: "Deslizar a la Izquierda",
    opt_trans_slide_right: "Deslizar a la Derecha",
    opt_trans_slide_up: "Deslizar hacia Arriba",
    opt_trans_wipe: "Barrido Horizontal",
    opt_trans_random: "Mezcla Aleatoria",
    lbl_videos: "Modo de Video",
    opt_vid_play: "Reproducir Video en Vivo en Mosaicos",
    opt_vid_skip: "Omitir Videos",
    opt_vid_still: "Mostrar Miniatura Estática",
    lbl_max_vid: "Duración Máxima de Video (segundos)",
    lbl_video_audio: "Reproducir Audio de Video",
    lbl_video_volume: "Volumen del Video",
    lbl_fit: "Ajuste de Foto Individual",
    opt_fit_blur: "Contener sobre Fondo Bokeh Oscuro",
    opt_fit_contain: "Contener con Barras Negras",
    opt_fit_cover: "Recorte Central Pantalla Completa",
    lbl_rotate: "Rotación de Pantalla",
    opt_rot_270: "270° (Vertical)",
    opt_rot_90: "90° (Vertical Invertido)",
    opt_rot_0: "0° (Horizontal)",
    opt_rot_180: "180° (Horizontal Invertido)",
    lbl_refresh: "Intervalo de Sincronización (horas)",
    lbl_shuffle: "Mezclar Fotos y Videos Aleatoriamente",
    lbl_char_anim_enabled: "Personajes 2D Animados (Collages y Muro)",
    lbl_char_anim_styles: "Estilos de Personajes (Rostros Recortados)",
    hint_char_anim_styles: "Los personajes se asoman y saltan entre los marcos en diseños collage y Muro de Fotos.",
    char_style_chibi: "Chibi Sudadera",
    char_style_doodle: "Garabato Ink",
    char_style_astronaut: "Astronauta",
    char_style_hero: "Superhéroe",
    char_style_party: "Fiesta",
    lbl_night_enabled: "Activar Modo Nocturno Programado",
    lbl_night_start: "Inicio del Modo Nocturno (Dormir)",
    lbl_night_end: "Fin del Modo Nocturno (Despertar)",
    lbl_timezone: "Zona Horaria del Marco (Horario Nocturno y Reloj)",
    opt_tz_auto: "Auto — Detectar por Ubicación IP del Marco",
    opt_tz_auto_detected: "Auto — Ubicación IP del Marco ({tz})",
    btn_save_settings: "Guardar y Aplicar Configuración",
    btn_saving_settings: "Guardando y Aplicando...",
    btn_saved_settings: "¡Guardado y Aplicado!",
    sec_security: "Seguridad y Contraseña",
    lbl_pw_current: "Contraseña Actual",
    lbl_pw_new: "Nueva Contraseña",
    ph_pw_new: "Al menos 4 caracteres",
    lbl_pw_confirm: "Confirmar Nueva Contraseña",
    btn_save_pw: "Actualizar Contraseña",
    sec_system: "Control del Sistema y Registro RAM",
    btn_refresh_log: "Actualizar Registro",
    btn_exit_app: "Salir del Marco de Fotos",
    badge_night: "Modo Nocturno",
    badge_paused: "En Pausa",
    badge_active: "Activo",
    stat_items_fmt: "{prefix}{photos} elementos ({videos} videos)",
    stat_night_disabled: "Desactivado (24/7 Encendido)",
    msg_signed_in: "Sesión iniciada correctamente",
    msg_invalid_pw: "Contraseña incorrecta",
    msg_settings_saved_banner: "Configuración guardada a las {time}. Fuente: {source} • Diseño: {layout} ({duration}s)",
    msg_source_album: "Álbum ({album})",
    msg_source_demo: "Paquete Demo Integrado",
    msg_pw_mismatch: "Las contraseñas nuevas no coinciden",
    msg_pw_updated: "Contraseña actualizada correctamente. Tu sesión sigue activa.",
    confirm_exit_app: "¿Salir y cerrar la aplicación del marco de fotos ahora? El portal web quedará sin conexión hasta volver a iniciarla.",
    confirm_exit_app_all: "¿Salir y cerrar la aplicación en TODOS los marcos conectados ahora? Sus portales web quedarán sin conexión hasta volver a iniciarlos.",
    btn_cancel: "Cancelar",
    badge_offline: "Sin Conexión",
    msg_exited_offline: "Marco de fotos cerrado. El portal web está ahora sin conexión hasta que se vuelva a iniciar la aplicación.",
    sec_fleet: "Marcos Conectados (Flota LAN)",
    btn_scan_fleet: "Escanear LAN",
    btn_add_peer: "Añadir IP",
    ph_add_peer: "192.168.86.x o photoframe-2.local:8080",
    btn_connect_peer: "Conectar",
    fleet_all_frames: "Todos los Marcos ({count})",
    fleet_all_sub: "Difusión a todos los marcos activos",
    fleet_this_frame: "Este Marco",
    chip_fleet_single: "Red LAN",
    chip_fleet_multi: "{count} Marcos",
    target_controlling_self: "Controlando: {host} ({ip} — Este Marco)",
    target_controlling_peer: "Controlando Marco Remoto: {host} ({ip})",
    target_controlling_all: "Modo Difusión: Las acciones y ajustes se aplicarán a los {count} marcos activos.",
    fleet_locked_badge: "Bloqueado",
    fleet_locked_sub: "Contraseña distinta • Toca para desbloquear",
    fleet_all_sub_locked: "{unlocked} desbloqueados • {locked} bloqueados (omitidos)",
    target_controlling_all_locked: "Modo Difusión: Se aplica a {unlocked} marcos desbloqueados ({locked} bloqueados omitidos).",
    peer_auth_title: "Desbloquear Marco",
    peer_auth_desc: "Introduce la contraseña de administrador de {host} ({ip}) para gestionar este marco.",
    btn_unlock_peer: "Desbloquear",
    msg_peer_unlocked: "Marco desbloqueado y conectado",
    lbl_pwd: "Código de Extracción Baidu Pan (pwd)",
    ph_pwd: "Código de 4 caracteres (opcional si ?pwd= está en la URL)",
    sec_update: "Actualización Automática e Instalador APK",
    lbl_update_url: "Enlace de Descarga de Actualización APK",
    lbl_update_git: "Actualización Automática Git (sincroniza origin/main al iniciar y cada 6 h)",
    lbl_update_broadcast: "Enviar actualización automática a todos los marcos Raspberry Pi (Git) y Android TV (OTA APK)",
    btn_check_update: "Guardar y Buscar Actualización",
    btn_check_update_git: "Buscar y Aplicar Actualización",
    btn_push_update_all: "Actualizar Todos los Marcos",
    lbl_apk_upload: "O Subir e Instalar Archivo .apk Directamente",
    btn_upload_apk: "Subir e Instalar APK",
    msg_select_apk: "Por favor selecciona un archivo .apk primero",
    sec_webframe: "Visor Web (/frame)",
    webframe_desc: "Ve la presentación en vivo desde cualquier navegador en tu Wi-Fi sin iniciar sesión. Cada navegador tiene su propio orden independiente.",
    lbl_webframe_switch: "Activar o desactivar Visor Web",
    lbl_webframe_profile: "Calidad de Imagen y Perfil",
    lbl_webframe_url: "Dirección del Visor Web",
    opt_wf_auto: "Auto — Ajuste Inteligente (1080p HD / 768p Tablets Antiguas)",
    opt_wf_hd: "1080p HD — Resolución Completa y 9 Collages",
    opt_wf_legacy: "768p Estándar — Modo Ligero para Tablets Antiguas",
    btn_wf_turn_on: "Activar Visor Web",
    btn_wf_turn_off: "Desactivar Visor Web",
    btn_wf_open: "Abrir /frame",
    btn_open_webframe: "Abrir Visor Web (/frame)",
    lbl_weather_city: "Ciudad del Clima (/frame)",
    ph_weather_city: "Auto (IP) o ej. Madrid / San Francisco",
    lbl_weather_unit: "Unidad de Temperatura (/frame)",
    opt_wu_auto: "Auto (°C / °F)",
    opt_wu_c: "°C (Celsius)",
    opt_wu_f: "°F (Fahrenheit)",
    btn_save_weather: "Guardar Ciudad",
    lbl_webframe_scale: "Tamaño de Reloj y Clima (/frame)",
    opt_wfs_small: "Pequeño (0.75× Compacto)",
    opt_wfs_medium: "Mediano (1.0× Estándar — Predet.)",
    opt_wfs_large: "Grande (1.35× Extra Grande)",
    lbl_vpn_only_admin: "Acceso Admin solo por VPN (Redirigir clientes Wi-Fi en :8080 a /frame y bloquear APIs admin)",
    lbl_saved_albums: "Álbumes y Carpetas Guardados (Cifrados Localmente)",
    saved_albums_empty: "Aún no hay enlaces guardados. Los álbumes y carpetas conectados con éxito se cifran y guardan aquí.",
    btn_use_saved_album: "Cambiar",
    badge_saved_active: "Activo",
    lbl_active_albums: "Álbumes activos ({count})",
    btn_add_album: "+ Añadir álbum",
    btn_add_saved_album: "+ Añadir",
    badge_multi_active: "{count} álbumes activos",
    msg_album_added: "Álbum añadido ({count} activos)",
    msg_album_removed: "Álbum quitado ({count} activos)",
    msg_same_service_only: "Este marco solo admite enlaces de {service} (no se pueden mezclar Google Photos y Baidu Pan).",
    msg_enter_album_url: "Introduce primero un enlace compartido de álbum o carpeta.",
    broadcast_settings_note: "Modo Difusión: Solo se muestran los ajustes compartidos. Selecciona un marco individual para cambiar su URL, Hostname, Rotación o APK.",
    broadcast_pw_note: "Modo Difusión: El cambio de contraseña está desactivado al gestionar todos los marcos. Selecciona un marco individual arriba para actualizar su contraseña.",
    lbl_frame_picker: "Marco bajo control",
    opt_manage_frames: "Gestionar marcos…",
    broadcast_admin_note: "Modo Difusión: el Visor Web, la actualización y Salir son controles de cada marco. Elige un marco en la cabecera para usarlos.",
    btn_control_frame: "Controlar",
    badge_controlling_now: "Controlando",
    btn_remove_frame: "Quitar",
    fleet_manage_hint: "Cambia de marco desde el menú de la cabecera. Usa esta lista para añadir, desbloquear o quitar marcos.",
    lbl_dark_theme_switch: "Tema oscuro",
    btn_theme_light: "Claro",
    btn_theme_dark: "Oscuro",
    title_toggle_theme: "Alternar tema oscuro",
    sec_timeline_heatmap: "Mapa de Calor de Línea de Tiempo",
    heatmap_desc: "Distribución en todo el espectro temporal de las fotos mostradas en la presentación según su fecha de creación.",
    stat_hm_span: "Rango Temporal",
    stat_hm_dated: "Con Fecha",
    stat_hm_shown: "Únicas Mostradas",
    stat_hm_plays: "Total Mostradas",
    hm_legend_lib: "Biblioteca Disponible",
    hm_legend_low: "Mostradas (Bajo)",
    hm_legend_med: "Medio",
    hm_legend_high: "Alto",
    hm_matrix_title: "Cuadrícula de Calor Año × Mes",
    hm_hover_hint: "Toca o pasa el cursor por cualquier barra o celda para ver el detalle por fecha de creación.",
    hm_empty_library: "Indexando fechas de creación del álbum…",
    hm_bucket_detail_fmt: "{period}: {shown} / {total} fotos mostradas ({pct}%) • {plays} reproducciones",
    hm_undated_fmt: "{dated} con fecha ({undated} sin fecha)"
  },
  de: {
    skip_to_main: "Zum Hauptinhalt springen",
    login_title: "Bilderrahmen-Anmeldung",
    default_pw_hint: "Das Standardpasswort lautet <b>admin</b>. Sie können es nach der Anmeldung ändern.",
    lbl_password: "Passwort",
    ph_password: "Passwort eingeben",
    btn_signin: "Anmelden",
    portal_title: "Bilderrahmen-Portal",
    btn_signout: "Abmelden",
    default_pw_banner: "Sie verwenden das Standardpasswort (<b>admin</b>). Öffnen Sie den Tab <b>Rahmen & Admin</b>, um es zu ändern.",
    nav_sections_aria: "Bereiche",
    nav_control: "Fernbedienung",
    nav_display: "Einstellungen",
    nav_system: "Rahmen & Admin",
    sec_remote: "Schnellsteuerung",
    stat_album: "Album-Medien",
    stat_layout: "Layout-Modus",
    stat_night: "Nachtmodus-Zeitplan",
    stat_display: "Anzeige",
    btn_wake_sleep: "Wach / Ruhemodus",
    btn_wake_now: "Bildschirm aufwecken",
    btn_sleep_now: "Ruhemodus aktivieren",
    btn_prev: "Zurück",
    btn_pause: "Pause / Fortsetzen",
    btn_next: "Weiter",
    btn_resync: "Album synchronisieren",
    btn_demo: "Demo abspielen",
    btn_test_vid: "Videos testen",
    sec_recent_stream: "Neueste Fotos abspielen",
    btn_recent_5: "Neueste (5 Min.)",
    btn_recent_10: "Neueste (10 Min.)",
    btn_recent_stop: "Beenden",
    recent_active_fmt: "Neueste {count} Medien • noch {time}",
    recent_refreshing: "Suche nach neuen Fotos...",
    sec_settings: "Album, Collagen & Zeitplan",
    sec_advanced_options: "Erweiterte Anzeige- & Netzwerkoptionen",
    lbl_album: "Geteilte Google Fotos Album-URL (leer oder 'demo' für Demo-Paket)",
    ph_album: "https://photos.app.goo.gl/... (oder leer für Demo)",
    lbl_album_baidu: "Geteilte Baidu Pan Ordner-URL (leer oder 'demo' für Demo-Paket)",
    ph_album_baidu: "https://pan.baidu.com/s/1... oder ?pwd=xxxx (oder leer für Demo)",
    lbl_device_name: "Geräte-Hostname (.local — automatische Nummerierung)",
    ph_device_name: "photoframe (z. B. wohnzimmer)",
    lbl_language: "Sprache",
    lbl_layout: "Layout / Collagen-Stil",
    opt_layout_collage: "Collagen-Mix (Alle 9 Raster + Hochformat)",
    opt_layout_photo_wall: "Google Fotowand (Max. 3 Abzüge)",
    opt_layout_single: "Nur Einzelbild-Vollbild",
    opt_layout_trio: "Grid Trio (1 Quer + 2 Hoch)",
    opt_layout_classic5: "Grid Classic 5 (1 Hauptbild + 2H + 2Q)",
    opt_layout_mosaic7: "Grid Mosaic 7 (Wechselnde Teilung)",
    opt_layout_sidebar9: "Grid Sidebar 9 (Links gestapelt + Rechts Hauptbild)",
    opt_layout_mondrian8: "Grid Mondrian 8 (Symmetrisches Mosaik)",
    opt_layout_323: "Grid 3-2-3 (3H + 2Q + 3H)",
    opt_layout_stack: "Stack 2 (2 Querformat)",
    opt_layout_triple: "Stack 3 (3 Querformat)",
    opt_layout_bento: "Bento 4 (4 Querformat)",
    lbl_duration: "Anzeigedauer (Sekunden)",
    lbl_transition: "Folienübergang",
    opt_trans_none: "Keiner (Direkter Schnitt — Standard)",
    opt_trans_fade: "Überblenden (Crossfade)",
    opt_trans_fade_black: "Schwarzblende",
    opt_trans_slide_left: "Nach links schieben",
    opt_trans_slide_right: "Nach rechts schieben",
    opt_trans_slide_up: "Nach oben schieben",
    opt_trans_wipe: "Horizontaler Wischübergang",
    opt_trans_random: "Zufälliger Übergangs-Mix",
    lbl_videos: "Videomodus",
    opt_vid_play: "Live-Video in Kacheln abspielen",
    opt_vid_skip: "Videos überspringen",
    opt_vid_still: "Statisches Vorschaubild anzeigen",
    lbl_max_vid: "Maximale Videodauer (Sekunden)",
    lbl_video_audio: "Videoton abspielen",
    lbl_video_volume: "Videolautstärke",
    lbl_fit: "Einzelbild-Anpassung",
    opt_fit_blur: "Einpassen über Bokeh-Hintergrund",
    opt_fit_contain: "Einpassen mit schwarzen Balken",
    opt_fit_cover: "Mittig zuschneiden (Cover)",
    lbl_rotate: "Bildschirmdrehung",
    opt_rot_270: "270° (Hochformat)",
    opt_rot_90: "90° (Hochformat gedreht)",
    opt_rot_0: "0° (Querformat)",
    opt_rot_180: "180° (Querformat gedreht)",
    lbl_refresh: "Auto-Sync-Intervall (Stunden)",
    lbl_shuffle: "Fotos & Videos zufällig mischen",
    lbl_char_anim_enabled: "Animierte 2D-Charaktere (Collagen & Fotowand)",
    lbl_char_anim_styles: "Charakter-Stile (Ausgeschnittene Köpfe)",
    hint_char_anim_styles: "Charaktere lugen hinter Kachelrändern hervor und hüpfen zwischen Collagen.",
    char_style_chibi: "Chibi-Hoodie",
    char_style_doodle: "Skizzen-Doodle",
    char_style_astronaut: "Astronaut",
    char_style_hero: "Mini-Superheld",
    char_style_party: "Party-Freund",
    lbl_night_enabled: "Geplanten Nachtmodus aktivieren",
    lbl_night_start: "Nachtmodus Start (Ruhemodus)",
    lbl_night_end: "Nachtmodus Ende (Aufwachen)",
    lbl_timezone: "Zeitzone des Rahmens (Nachtmodus-Zeitplan & Uhr)",
    opt_tz_auto: "Auto — Über Rahmen-IP-Standort erkennen",
    opt_tz_auto_detected: "Auto — Rahmen-IP-Standort ({tz})",
    btn_save_settings: "Einstellungen speichern & anwenden",
    btn_saving_settings: "Speichern & Anwenden...",
    btn_saved_settings: "Gespeichert & Angewendet!",
    sec_security: "Sicherheit & Passwort ändern",
    lbl_pw_current: "Aktuelles Passwort",
    lbl_pw_new: "Neues Passwort",
    ph_pw_new: "Mindestens 4 Zeichen",
    lbl_pw_confirm: "Neues Passwort bestätigen",
    btn_save_pw: "Passwort aktualisieren",
    sec_system: "Systemsteuerung & RAM-Protokoll",
    btn_refresh_log: "Protokoll aktualisieren",
    btn_exit_app: "Bilderrahmen beenden",
    badge_night: "Nachtmodus",
    badge_paused: "Pausiert",
    badge_active: "Aktiv",
    stat_items_fmt: "{prefix}{photos} Elemente ({videos} Videos)",
    stat_night_disabled: "Deaktiviert (24/7 An)",
    msg_signed_in: "Erfolgreich angemeldet",
    msg_invalid_pw: "Ungültiges Passwort",
    msg_settings_saved_banner: "Einstellungen um {time} gespeichert! Quelle: {source} • Layout: {layout} ({duration}s)",
    msg_source_album: "Geteiltes Album ({album})",
    msg_source_demo: "Demo-Showcase-Paket",
    msg_pw_mismatch: "Neue Passwörter stimmen nicht überein",
    msg_pw_updated: "Passwort erfolgreich aktualisiert. Ihre Sitzung bleibt aktiv.",
    confirm_exit_app: "Bilderrahmen-App jetzt beenden und schließen? Das Web-Steuerportal bleibt offline, bis die App wieder gestartet wird.",
    confirm_exit_app_all: "Bilderrahmen-App auf ALLEN verbundenen Rahmen jetzt beenden? Die Web-Steuerportale bleiben bis zum Neustart offline.",
    btn_cancel: "Abbrechen",
    badge_offline: "Offline (Beendet)",
    msg_exited_offline: "Bilderrahmen beendet. Das Web-Steuerportal ist jetzt offline, bis die App wieder gestartet wird.",
    sec_fleet: "Verbundene Rahmen (LAN-Flotte)",
    btn_scan_fleet: "LAN scannen",
    btn_add_peer: "IP hinzufügen",
    ph_add_peer: "192.168.86.x oder photoframe-2.local:8080",
    btn_connect_peer: "Verbinden",
    fleet_all_frames: "Alle Rahmen ({count})",
    fleet_all_sub: "Smart-Broadcast an alle aktiven Rahmen",
    fleet_this_frame: "Dieser Rahmen",
    chip_fleet_single: "LAN-Geräte",
    chip_fleet_multi: "{count} Rahmen",
    target_controlling_self: "Steuerung: {host} ({ip} — Dieser Rahmen)",
    target_controlling_peer: "Fernsteuerung: {host} ({ip})",
    target_controlling_all: "Broadcast-Modus: Aktionen und gemeinsame Einstellungen gelten gleichzeitig für alle {count} Rahmen.",
    fleet_locked_badge: "Gesperrt",
    fleet_locked_sub: "Anderes Passwort • Zum Entsperren tippen",
    fleet_all_sub_locked: "{unlocked} entsperrt • {locked} gesperrt (übersprungen)",
    target_controlling_all_locked: "Broadcast-Modus: Gilt für {unlocked} entsperrte Rahmen ({locked} gesperrte übersprungen).",
    peer_auth_title: "Bilderrahmen entsperren",
    peer_auth_desc: "Geben Sie das Administrator-Passwort für {host} ({ip}) ein, um diesen Rahmen zu verwalten.",
    btn_unlock_peer: "Entsperren",
    msg_peer_unlocked: "Rahmen entsperrt und verbunden",
    lbl_pwd: "Baidu Pan Extraktionscode (pwd)",
    ph_pwd: "4-stelliger Code (optional wenn ?pwd= in URL)",
    sec_update: "App-Auto-Update & APK-Installation",
    lbl_update_url: "APK-Update-Download-Link",
    lbl_update_git: "Git-Auto-Update (aktualisiert origin/main beim Start & alle 6 Std.)",
    lbl_update_broadcast: "Auto-Update an alle verbundenen Raspberry Pi (Git) & Android TV (OTA APK) Rahmen senden",
    btn_check_update: "Speichern & Auf Update prüfen",
    btn_check_update_git: "Jetzt auf Update prüfen",
    btn_push_update_all: "Update an alle Rahmen senden",
    lbl_apk_upload: "Oder .apk-Datei direkt hochladen & installieren",
    btn_upload_apk: "APK hochladen & installieren",
    msg_select_apk: "Bitte wählen Sie zuerst eine .apk-Datei aus",
    sec_webframe: "Web-Diashow-Viewer (/frame)",
    webframe_desc: "Zeigen Sie die Live-Diashow ohne Anmeldung in jedem Browser im WLAN an. Jeder Browser erhält eine eigene Reihenfolge.",
    lbl_webframe_switch: "Web-Viewer ein-/ausschalten",
    lbl_webframe_profile: "Bildqualität & Geräteprofil",
    lbl_webframe_url: "Web-Viewer-Adresse",
    opt_wf_auto: "Auto — Smart Match (1080p HD / 768p ältere Tablets)",
    opt_wf_hd: "1080p HD — Volle Auflösung & alle 9 Collagen",
    opt_wf_legacy: "768p Standard — Speicherschonend für ältere Tablets",
    btn_wf_turn_on: "Web-Viewer aktivieren",
    btn_wf_turn_off: "Web-Viewer deaktivieren",
    btn_wf_open: "/frame öffnen",
    btn_open_webframe: "Web-Viewer öffnen (/frame)",
    lbl_weather_city: "Wetter-Stadt (/frame)",
    ph_weather_city: "Auto (IP-Standort) oder z.B. Berlin / München",
    lbl_weather_unit: "Temperatureinheit (/frame)",
    opt_wu_auto: "Auto (°C / °F)",
    opt_wu_c: "°C (Celsius)",
    opt_wu_f: "°F (Fahrenheit)",
    btn_save_weather: "Stadt speichern",
    lbl_webframe_scale: "Uhr- & Wetter-Kachelgröße (/frame)",
    opt_wfs_small: "Klein (0.75× Kompakt)",
    opt_wfs_medium: "Mittel (1.0× Standard)",
    opt_wfs_large: "Groß (1.35× Extra Groß)",
    lbl_vpn_only_admin: "Admin-Zugriff nur über VPN (WLAN-Clients auf :8080 zu /frame weiterleiten & Admin-APIs sperren)",
    lbl_saved_albums: "Gespeicherte Alben & Ordner (Lokal verschlüsselt)",
    saved_albums_empty: "Noch keine Links gespeichert. Erfolgreich verbundene Alben und Ordner werden hier verschlüsselt abgelegt.",
    btn_use_saved_album: "Wechseln",
    badge_saved_active: "Aktiv",
    lbl_active_albums: "Aktive Alben ({count})",
    btn_add_album: "+ Album hinzufügen",
    btn_add_saved_album: "+ Hinzufügen",
    badge_multi_active: "{count} Alben aktiv",
    msg_album_added: "Album hinzugefügt ({count} aktiv)",
    msg_album_removed: "Album entfernt ({count} aktiv)",
    msg_same_service_only: "Dieser Rahmen unterstützt nur {service}-Links (Google Fotos und Baidu Pan nicht mischbar).",
    msg_enter_album_url: "Bitte zuerst eine freigegebene Album-URL eingeben.",
    broadcast_settings_note: "Broadcast-Modus: Nur gemeinsame Einstellungen werden angezeigt. Wählen Sie oben einen einzelnen Rahmen für Album-URL, Hostname oder Drehung.",
    broadcast_pw_note: "Broadcast-Modus: Passwortänderungen sind bei der Verwaltung aller Rahmen deaktiviert. Wählen Sie oben einen einzelnen Rahmen aus, um sein Passwort zu ändern.",
    lbl_frame_picker: "Gesteuerter Rahmen",
    opt_manage_frames: "Rahmen verwalten…",
    broadcast_admin_note: "Broadcast-Modus: Web-Viewer, App-Update und Beenden gelten pro Rahmen. Wählen Sie oben einen einzelnen Rahmen aus.",
    btn_control_frame: "Steuern",
    badge_controlling_now: "Wird gesteuert",
    btn_remove_frame: "Entfernen",
    fleet_manage_hint: "Rahmen wechseln Sie im Menü oben. Diese Liste dient zum Hinzufügen, Entsperren oder Entfernen von Rahmen.",
    lbl_dark_theme_switch: "Dunkles Design",
    btn_theme_light: "Hell",
    btn_theme_dark: "Dunkel",
    title_toggle_theme: "Dunkles Design umschalten",
    sec_timeline_heatmap: "Aufnahmedatum-Zeitachsen-Heatmap",
    heatmap_desc: "Verteilung der in der Diashow gezeigten Fotos über das gesamte verfügbare Aufnahmedatum-Spektrum.",
    stat_hm_span: "Zeitraum",
    stat_hm_dated: "Mit Datum",
    stat_hm_shown: "Einzeln Gezeigt",
    stat_hm_plays: "Anzeigen Gesamt",
    hm_legend_lib: "Verfügbare Fotos",
    hm_legend_low: "Gezeigt (Niedrig)",
    hm_legend_med: "Mittel",
    hm_legend_high: "Hoch",
    hm_matrix_title: "Jahr × Monat Aufnahmedatum-Raster",
    hm_hover_hint: "Tippen oder bewegen Sie die Maus über einen Balken oder ein Monatsfeld für Details.",
    hm_empty_library: "Aufnahmedaten werden indiziert…",
    hm_bucket_detail_fmt: "{period}: {shown} / {total} Fotos gezeigt ({pct}%) • {plays} Wiedergaben",
    hm_undated_fmt: "{dated} mit Datum ({undated} ohne Datum)"
  }
};

const PORTAL_TABS = ['control', 'display', 'system'];
let currentLang = localStorage.getItem('frame_lang') || 'en';
let currentTheme = (document.documentElement.getAttribute('data-theme') === 'light') ? 'light' : 'dark';
let activeTab = (function() {
  try {
    const s = sessionStorage.getItem('frame_active_tab');
    return PORTAL_TABS.includes(s) ? s : 'control';
  } catch (e) {
    return 'control';
  }
})();
let formPopulated = false;
let lastStatusSnapshot = null;
let selectedTarget = (function() {
  try {
    const ss = sessionStorage.getItem('frame_selected_target');
    if (ss) return ss;
    const ls = localStorage.getItem('frame_selected_target');
    if (ls) return ls;
  } catch (e) {}
  return 'self';
})();
let fleetNodes = [];
let activeTargetEdition = 'gphotos';
let activeTargetPlatform = 'linux';
let savedAlbumsList = [];
let activeAlbumsSelection = [];
let activeAlbumTitlesMap = {};
let activeAlbumsLocalDirty = false;
let lastActiveAlbumUrl = '';
let lastActiveAlbumTitle = '';
let portalExitedOffline = false;
let consecutiveStatusFailures = 0;
let lastModalTriggerEl = null;
let pendingAuthTarget = '';
let pendingSelectOnUnlock = true;
let lastAuthModalTriggerEl = null;
let statusReqSeq = 0;
let statusAbortCtrl = null;
let statusPollTimer = null;
let portalLangInitialized = false;
let hasLoadedFleetOnce = false;
let lastIsDefaultPassword = false;
let manageMode = false;
const settingsCacheByTarget = {};
let recentCountdownEndMs = 0;
let recentCountdownCount = 0;
let recentRefreshing = false;
let recentCountdownTimer = null;

function setSelectedTarget(target, persist = true) {
  selectedTarget = target || 'self';
  if (persist) {
    try { sessionStorage.setItem('frame_selected_target', selectedTarget); } catch (e) {}
    try { localStorage.setItem('frame_selected_target', selectedTarget); } catch (e) {}
  }
  updateRecentStreamUI();
}

function formatCountdownMMSS(sec) {
  const s = Math.max(0, Math.floor(sec));
  const mm = String(Math.floor(s / 60)).padStart(2, '0');
  const ss = String(s % 60).padStart(2, '0');
  return `${mm}:${ss}`;
}

function updateRecentStreamUI() {
  const banner = document.getElementById('recent-stream-banner');
  const txtEl = document.getElementById('recent-stream-text');
  const stopAllBtn = document.getElementById('btn-recent-stop-all');
  const remSec = recentCountdownEndMs > Date.now()
    ? Math.max(0, Math.ceil((recentCountdownEndMs - Date.now()) / 1000))
    : 0;
  const active = remSec > 0;
  if (banner && txtEl) {
    if (recentRefreshing && active) {
      txtEl.textContent = t('recent_refreshing');
      banner.classList.remove('hidden');
    } else if (active) {
      txtEl.textContent = t('recent_active_fmt', {
        count: recentCountdownCount,
        time: formatCountdownMMSS(remSec)
      });
      banner.classList.remove('hidden');
    } else {
      banner.classList.add('hidden');
    }
  }
  if (stopAllBtn) {
    stopAllBtn.classList.toggle('hidden', selectedTarget !== 'all');
  }
  if (active && !recentCountdownTimer) {
    recentCountdownTimer = setInterval(() => {
      if (recentCountdownEndMs <= Date.now()) {
        recentCountdownEndMs = 0;
        clearInterval(recentCountdownTimer);
        recentCountdownTimer = null;
        updateRecentStreamUI();
        fetchStatus(false);
        return;
      }
      updateRecentStreamUI();
    }, 1000);
  } else if (!active && recentCountdownTimer) {
    clearInterval(recentCountdownTimer);
    recentCountdownTimer = null;
  }
}

function scheduleStatusPoll(delayMs = 5000) {
  clearTimeout(statusPollTimer);
  statusPollTimer = setTimeout(() => fetchStatus(false, false), delayMs);
}

const FRAME_ACCENTS = [
  { name: 'azure', lightText: '#0A337B', lightBorder: '#1D52AF', lightTint: '#D9E6FC', darkText: '#A3BAE0', darkBorder: '#668BCC', darkTint: '#1F2C42' },
  { name: 'amber', lightText: '#7B3F0A', lightBorder: '#AF611D', lightTint: '#FCE9D9', darkText: '#E0C0A3', darkBorder: '#CC9666', darkTint: '#422F1F' },
  { name: 'emerald', lightText: '#0A7B20', lightBorder: '#1DAF3A', lightTint: '#D9FCE0', darkText: '#A3E0AF', darkBorder: '#66CC7A', darkTint: '#1F4226' },
  { name: 'violet', lightText: '#4C0A7B', lightBorder: '#721DAF', lightTint: '#EDD9FC', darkText: '#C7A3E0', darkBorder: '#A166CC', darkTint: '#331F42' },
  { name: 'magenta', lightText: '#7B0A42', lightBorder: '#AF1D66', lightTint: '#FCD9EB', darkText: '#E0A3C2', darkBorder: '#CC6699', darkTint: '#421F30' },
  { name: 'cyan', lightText: '#0A7B73', lightBorder: '#1DAFA6', lightTint: '#D9FCFA', darkText: '#A3E0DC', darkBorder: '#66CCC5', darkTint: '#1F4240' }
];
const ALL_FRAMES_ACCENT = {
  name: 'broadcast', lightText: '#2B2F36', lightBorder: '#4A5260', lightTint: '#E4E7EC', darkText: '#C9CDD4', darkBorder: '#8A919C', darkTint: '#2B2E34'
};

function resolveAccentColors(swatch) {
  const isLight = (currentTheme === 'light');
  return {
    text: isLight ? swatch.lightText : swatch.darkText,
    border: isLight ? swatch.lightBorder : swatch.darkBorder,
    tint: isLight ? swatch.lightTint : swatch.darkTint
  };
}

function setBtnLabel(elOrId, text) {
  const el = typeof elOrId === 'string' ? document.getElementById(elOrId) : elOrId;
  if (!el) return;
  const lbl = el.querySelector('.btn-label');
  if (lbl) {
    lbl.textContent = text;
  } else {
    el.textContent = text;
  }
}

function setBadgeContent(elOrId, cls, text) {
  const el = typeof elOrId === 'string' ? document.getElementById(elOrId) : elOrId;
  if (!el) return;
  if (cls) el.className = cls;
  const txtEl = el.querySelector('.badge-text');
  if (txtEl) {
    txtEl.textContent = text;
  } else {
    el.textContent = text;
  }
}

function escapeHtml(s) {
  return String(s || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function t(key, vars = {}) {
  const dict = I18N[currentLang] || I18N.en;
  let str = dict[key] || I18N.en[key] || key;
  for (const [k, v] of Object.entries(vars)) {
    str = str.replace(`{${k}}`, v);
  }
  return str;
}

/* -------- THEME SWITCHING (M3 HORIZONTAL SWITCH + OS PREFERENCE) -------- */
function updateThemeSwitches() {
  const isDark = (currentTheme === 'dark');
  const ariaLbl = t('lbl_dark_theme_switch');
  const tip = t('title_toggle_theme');
  ['login-theme-switch', 'header-theme-switch'].forEach(id => {
    const sw = document.getElementById(id);
    if (!sw) return;
    sw.selected = isDark;
    if (isDark) sw.setAttribute('selected', '');
    else sw.removeAttribute('selected');
    sw.setAttribute('aria-checked', String(isDark));
    sw.setAttribute('aria-label', ariaLbl);
    const wrap = sw.closest('.theme-switch-wrap');
    if (wrap) wrap.setAttribute('title', tip);
  });
}

function applyTheme(theme, persist = true) {
  currentTheme = (theme === 'light') ? 'light' : 'dark';
  document.documentElement.setAttribute('data-theme', currentTheme);
  if (persist) {
    try { localStorage.setItem('frame_theme', currentTheme); } catch (e) {}
  }
  updateThemeSwitches();
  if (Array.isArray(fleetNodes) && fleetNodes.length > 0) {
    renderFleetBar(fleetNodes);
  }
}

function toggleTheme() {
  applyTheme(currentTheme === 'dark' ? 'light' : 'dark', true);
}

function onThemeSwitchChange(el) {
  applyTheme(Boolean(el && el.selected) ? 'dark' : 'light', true);
}

function onThemeSwitchFallbackClick(ev, el) {
  if (window.customElements && window.customElements.get('md-switch')) return;
  if (ev) ev.preventDefault();
  const next = !(el && el.getAttribute('aria-checked') === 'true');
  applyTheme(next ? 'dark' : 'light', true);
}

function onThemeSwitchFallbackKey(ev, el) {
  if (window.customElements && window.customElements.get('md-switch')) return;
  if (ev.key === ' ' || ev.key === 'Enter') {
    ev.preventDefault();
    onThemeSwitchFallbackClick(ev, el);
  }
}

try {
  if (window.matchMedia) {
    const mq = window.matchMedia('(prefers-color-scheme: dark)');
    const onOsChange = function(ev) {
      try {
        const saved = localStorage.getItem('frame_theme');
        if (saved === 'light' || saved === 'dark') return;
      } catch (e) {}
      applyTheme(ev.matches ? 'dark' : 'light', false);
    };
    if (mq.addEventListener) mq.addEventListener('change', onOsChange);
    else if (mq.addListener) mq.addListener(onOsChange);
  }
} catch (e) {}

/* -------- 3-TAB NAVIGATION (M3 TABS + MOBILE BOTTOM NAV BAR) -------- */
function switchPortalTab(tabName, focusMobTab = false) {
  if (!PORTAL_TABS.includes(tabName)) tabName = 'control';
  activeTab = tabName;
  try { sessionStorage.setItem('frame_active_tab', tabName); } catch (e) {}
  if (manageMode && tabName !== 'system') {
    manageMode = false;
    renderFleetBar(fleetNodes);
  }

  PORTAL_TABS.forEach((name, idx) => {
    const isSel = (name === tabName);
    const panel = document.getElementById(`panel-${name}`);
    if (panel) panel.classList.toggle('hidden', !isSel);

    const dTab = document.getElementById(`tab-${name}`);
    if (dTab) {
      if (isSel) dTab.setAttribute('active', '');
      else dTab.removeAttribute('active');
    }

    const mTab = document.getElementById(`mob-tab-${name}`);
    if (mTab) {
      mTab.setAttribute('aria-selected', String(isSel));
      mTab.setAttribute('tabindex', isSel ? '0' : '-1');
      if (isSel && focusMobTab) mTab.focus();
    }
  });

  const desktopTabs = document.getElementById('desktop-m3-tabs');
  const activeIdx = PORTAL_TABS.indexOf(tabName);
  if (desktopTabs && typeof desktopTabs.activeTabIndex === 'number' && desktopTabs.activeTabIndex !== activeIdx) {
    desktopTabs.activeTabIndex = activeIdx;
  }
}

function onDesktopTabChange(tabsEl) {
  const idx = Number(tabsEl && tabsEl.activeTabIndex);
  if (idx >= 0 && idx < PORTAL_TABS.length) {
    switchPortalTab(PORTAL_TABS[idx]);
  }
}

function onDesktopTabFallback(tabName, idx) {
  if (window.customElements && window.customElements.get('md-tabs')) return;
  switchPortalTab(tabName);
}

function onTabListKeyDown(ev, curTab) {
  const idx = PORTAL_TABS.indexOf(curTab);
  if (idx < 0) return;
  let nextIdx = -1;
  if (ev.key === 'ArrowRight') nextIdx = (idx + 1) % PORTAL_TABS.length;
  else if (ev.key === 'ArrowLeft') nextIdx = (idx - 1 + PORTAL_TABS.length) % PORTAL_TABS.length;
  else if (ev.key === 'Home') nextIdx = 0;
  else if (ev.key === 'End') nextIdx = PORTAL_TABS.length - 1;
  if (nextIdx >= 0) {
    ev.preventDefault();
    switchPortalTab(PORTAL_TABS[nextIdx], true);
  }
}

function openPasswordTab() {
  if (manageMode) setManageMode(false);
  if (selectedTarget === 'all') {
    selectFleetTarget('self');
  }
  switchPortalTab('system');
  setTimeout(() => {
    const pwCard = document.getElementById('card-password');
    if (pwCard && typeof pwCard.scrollIntoView === 'function') pwCard.scrollIntoView({block: 'start'});
    const pwEl = document.getElementById('pw-current');
    if (pwEl && !pwEl.disabled) pwEl.focus();
  }, 60);
}

/* -------- FLEET DRAWER & PROGRESSIVE DISCLOSURE -------- */
function renderHeaderPicker() {
  const sel = document.getElementById('header-frame-select');
  const badge = document.getElementById('header-frame-badge');
  if (!sel) return;
  const multi = fleetNodes.length > 1;
  const selfNode = fleetNodes.find(n => n.is_self) || fleetNodes[0] || {};
  const unlockedCnt = fleetNodes.filter(n => n.online !== false && (n.is_self || !n.locked)).length;
  let peerIdx = 0;
  const opts = [];
  if (multi) {
    opts.push({v: 'all', label: t('fleet_all_frames', {count: unlockedCnt}), swatch: ALL_FRAMES_ACCENT, letter: 'ALL'});
  }
  fleetNodes.forEach((node, i) => {
    const swatch = node.is_self ? FRAME_ACCENTS[0] : FRAME_ACCENTS[1 + (peerIdx++ % (FRAME_ACCENTS.length - 1))];
    const letter = String.fromCharCode(65 + (i % 26));
    const host = node.mdns_hostname || node.ip || node.id;
    let label = multi ? `${letter} · ${host}` : host;
    if (node.is_self && multi) label += ` (${t('fleet_this_frame')})`;
    if (!node.is_self && node.locked) label += ` 🔒 ${t('fleet_locked_badge')}`;
    else if (node.online === false) label += ' (offline)';
    opts.push({v: node.is_self ? 'self' : node.id, label, swatch, letter});
  });
  const cur = manageMode ? '__manage__' : ((selectedTarget === 'all') ? 'all'
    : ((selectedTarget === 'self' || (selfNode && selectedTarget === selfNode.id)) ? 'self' : selectedTarget));
  sel.innerHTML = opts.map(o => `<option value="${escapeHtml(o.v)}"${o.v === cur ? ' selected' : ''}>${escapeHtml(o.label)}</option>`).join('')
    + `<option value="__manage__">${escapeHtml(t('opt_manage_frames'))}</option>`;
  sel.value = cur;
  sel.setAttribute('aria-label', t('lbl_frame_picker'));
  const active = manageMode ? null : (opts.find(o => o.v === cur) || opts[0]);
  if (badge) {
    if (multi && active) {
      const c = resolveAccentColors(active.swatch);
      badge.textContent = active.letter;
      badge.classList.remove('hidden');
      if (badge.style && typeof badge.style.setProperty === 'function') {
        badge.style.setProperty('--pill-border', c.border);
        badge.style.setProperty('--pill-tint', c.tint);
      }
      if (sel.style && typeof sel.style.setProperty === 'function') sel.style.setProperty('border-color', c.border);
    } else {
      badge.classList.add('hidden');
      if (sel.style && typeof sel.style.removeProperty === 'function') sel.style.removeProperty('border-color');
    }
  }
}

function onHeaderFrameChange(sel) {
  const v = sel ? sel.value : '';
  if (v === '__manage__') {
    switchPortalTab('system');
    setManageMode(true);
    setTimeout(() => {
      const card = document.getElementById('fleet-card');
      if (card && typeof card.scrollIntoView === 'function') card.scrollIntoView({block: 'start'});
    }, 60);
    return;
  }
  selectFleetTarget(v || 'self');
  renderHeaderPicker();
}

function setManageMode(on) {
  manageMode = Boolean(on);
  renderFleetBar(fleetNodes);
}

function updateFleetCardVisibility() {
  renderHeaderPicker();
}

function syncNightFieldsVisibility() {
  const enabled = Boolean(document.getElementById('cfg-night-enabled')?.checked);
  ['group-night-start', 'group-night-end'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.style.opacity = enabled ? '1' : '0.55';
  });
}

function updateTimezoneAutoLabel(detectedTz, effectiveTz) {
  const autoOpt = document.getElementById('opt-tz-auto');
  if (!autoOpt) return;
  const tzHint = (detectedTz && detectedTz !== 'auto')
    ? detectedTz
    : ((effectiveTz && effectiveTz !== 'auto') ? effectiveTz : '');
  if (tzHint) {
    autoOpt.textContent = t('opt_tz_auto_detected', {tz: tzHint});
  } else {
    autoOpt.textContent = t('opt_tz_auto');
  }
}

function ensureTimezoneOptionExists(tzVal) {
  if (!tzVal || tzVal === 'auto') return;
  const sel = document.getElementById('cfg-timezone');
  if (!sel) return;
  const exists = Array.from(sel.options).some(o => o.value === tzVal);
  if (!exists) {
    const opt = document.createElement('option');
    opt.value = tzVal;
    opt.textContent = tzVal;
    sel.appendChild(opt);
  }
}

function syncVideoVolumeLabel(val) {
  const lbl = document.getElementById('cfg-video-volume-val');
  const v = Math.max(0, Math.min(100, Math.round(Number(val) || 0)));
  if (lbl) lbl.textContent = `${v}%`;
}

function syncVideoAudioFieldsVisibility() {
  const mode = document.getElementById('cfg-videos')?.value || 'play';
  const audioChecked = Boolean(document.getElementById('cfg-video-audio')?.checked);
  const audioGrp = document.getElementById('group-video-audio');
  const volGrp = document.getElementById('group-video-volume');
  const volInput = document.getElementById('cfg-video-volume');
  if (audioGrp) audioGrp.style.opacity = (mode === 'play') ? '1' : '0.5';
  if (volGrp) volGrp.style.opacity = (mode === 'play' && audioChecked) ? '1' : '0.5';
  if (volInput) volInput.disabled = (mode !== 'play' || !audioChecked);
}
document.getElementById('cfg-videos')?.addEventListener('change', syncVideoAudioFieldsVisibility);

const VALID_CHAR_ANIM_STYLES = ['chibi', 'doodle', 'astronaut', 'hero', 'party'];

function normalizeCharAnimStyles(raw) {
  const items = Array.isArray(raw)
    ? raw.map(x => String(x || '').trim().toLowerCase())
    : (typeof raw === 'string' ? raw.split(',').map(x => x.trim().toLowerCase()) : VALID_CHAR_ANIM_STYLES.slice());
  const set = new Set(items.filter(Boolean));
  const out = VALID_CHAR_ANIM_STYLES.filter(s => set.has(s));
  return out.length ? out : ['chibi'];
}

function getSelectedCharAnimStyles() {
  const btns = Array.from(document.querySelectorAll('#char-anim-chips .char-anim-chip.active'));
  const picked = btns.map(b => b.getAttribute('data-char-style')).filter(Boolean);
  return picked.length ? normalizeCharAnimStyles(picked) : ['chibi'];
}

function applyCharAnimStylesToUi(raw) {
  const activeSet = new Set(normalizeCharAnimStyles(raw));
  document.querySelectorAll('#char-anim-chips .char-anim-chip').forEach(btn => {
    const st = btn.getAttribute('data-char-style');
    const on = activeSet.has(st);
    btn.classList.toggle('active', on);
    btn.setAttribute('aria-pressed', on ? 'true' : 'false');
  });
}

function toggleCharAnimChip(btn) {
  if (!btn) return;
  const isActive = btn.classList.contains('active');
  const activeCount = document.querySelectorAll('#char-anim-chips .char-anim-chip.active').length;
  if (isActive && activeCount <= 1) {
    showToast(t('hint_char_anim_styles'));
    return;
  }
  const next = !isActive;
  btn.classList.toggle('active', next);
  btn.setAttribute('aria-pressed', next ? 'true' : 'false');
}

function syncCharAnimFieldsVisibility() {
  const enabled = Boolean(document.getElementById('cfg-char-anim-enabled')?.checked);
  const grp = document.getElementById('group-char-anim-styles');
  if (grp) grp.classList.toggle('hidden', !enabled);
}

/* -------- SAVED ALBUMS -------- */
const googlePhotosSvg = `<svg width="18" height="18" aria-label="Google Photos" role="img" viewBox="0 0 24 24"><path fill="#EA4335" d="M12 2A5 5 0 0 1 12 12Z"/><path fill="#4285F4" d="M22 12A5 5 0 0 1 12 12Z"/><path fill="#34A853" d="M12 22A5 5 0 0 1 12 12Z"/><path fill="#FBBC04" d="M2 12A5 5 0 0 1 12 12Z"/></svg>`;
const baiduPanSvg = `<svg width="18" height="18" aria-label="Baidu Pan" role="img" viewBox="0 0 24 24"><path fill="#06A7FF" d="M19.35 10.04C18.67 6.59 15.64 4 12 4 9.11 4 6.6 5.64 5.35 8.04 2.34 8.36 0 10.91 0 14c0 3.31 2.69 6 6 6h13c2.76 0 5-2.24 5-5 0-2.64-2.05-4.78-4.65-4.96z"/><circle cx="9.2" cy="14.6" r="1.4" fill="#FFFFFF"/><circle cx="14.8" cy="14.6" r="1.4" fill="#FFFFFF"/><circle cx="12" cy="11.4" r="1.5" fill="#FFFFFF"/></svg>`;

function isGenericOrUrlAlbumName(val, url) {
  const s = String(val || '').trim();
  if (!s) return true;
  const rawUrl = String(url || '').trim();
  const shortUrl = rawUrl.replace(/^https?:\\/\\//i, '');
  if (rawUrl && (s === rawUrl || s === shortUrl)) return true;
  if (/^https?:\\/\\//i.test(s) || /^(?:photos\\.app\\.goo\\.gl|photos\\.google\\.com|pan\\.baidu\\.com)\\//i.test(s)) return true;
  return /^(?:google\\s*photos?(?:\\s*album)?|shared\\s*album|google\\/baidu(?:\\s*photo)?\\s*album|baidu\\s*pan(?:\\s*album)?|baidu\\s*photo\\s*album|百度网盘(?:-分享文件)?|分享文件|demo|none|default)$/i.test(s);
}

function formatSavedAlbumTitle(item, isCurrent, activeTitle) {
  const url = String(item.album || '').trim();
  const rawName = String(item.name || '').trim();
  if (isCurrent && !isGenericOrUrlAlbumName(activeTitle, url)) {
    return { title: String(activeTitle).trim(), hasNamedTitle: true };
  }
  if (!isGenericOrUrlAlbumName(rawName, url)) {
    return { title: rawName, hasNamedTitle: true };
  }
  const urlPath = url.split('?')[0].replace(/\\/+$/, '');
  const slug = urlPath.split('/').filter(Boolean).pop() || '';
  const shortUrl = url.replace(/^https?:\\/\\//i, '');
  return { title: slug || shortUrl, hasNamedTitle: false };
}

function normalizeAlbumCompareKey(rawUrl) {
  const s = String(rawUrl || '').trim();
  if (!s || s.toLowerCase() === 'demo') return '';
  return s
    .replace(/^https?:\\/\\//i, '')
    .replace(/[\\?&]pwd=[^&#]+/i, '')
    .replace(/[\\?&]+$/, '')
    .replace(/\\/+$/, '');
}

function detectServiceFromUrl(rawUrl) {
  const lower = String(rawUrl || '').trim().toLowerCase();
  if (lower.includes('pan.baidu.com')) return 'baidupan';
  if (lower.includes('photos.app.goo.gl') || lower.includes('photos.google.com')) return 'gphotos';
  return activeTargetEdition || 'gphotos';
}

function isAlbumCompatibleWithTarget(rawUrl, entryEdition) {
  const targetEd = (activeTargetEdition === 'baidupan') ? 'baidupan' : 'gphotos';
  const url = String(rawUrl || '').trim().toLowerCase();
  if (url.includes('pan.baidu.com')) return targetEd === 'baidupan';
  if (url.includes('photos.app.goo.gl') || url.includes('photos.google.com')) return targetEd === 'gphotos';
  if (entryEdition === 'baidupan' || entryEdition === 'gphotos') return entryEdition === targetEd;
  return true;
}

function parseAlbumEntriesFromText(rawText, fallbackPwd) {
  const text = String(rawText || '').trim();
  if (!text || text.toLowerCase() === 'demo') return [];
  const urls = text.match(/https?:\\/\\/[^\\s"'<>]+/gi) || [];
  let sharedPwd = String(fallbackPwd || '').trim();
  if (!sharedPwd) {
    const pm = text.match(/(?:提取码|密码|pwd)\\s*[:：=]?\\s*([a-zA-Z0-9]{4})/i);
    if (pm) sharedPwd = pm[1];
  }
  const candidates = urls.length ? urls : [text];
  const out = [];
  const seen = new Set();
  for (const cand of candidates) {
    let u = String(cand || '').trim().replace(/[),.;'"，。；》」』]+$/g, '');
    if (!u || u.toLowerCase() === 'demo') continue;
    let itemPwd = sharedPwd;
    const qp = u.match(/[\\?&]pwd=([a-zA-Z0-9]{4})/i);
    if (qp) itemPwd = qp[1];
    if (u.toLowerCase().includes('pan.baidu.com')) {
      u = u.replace(/[\\?&]pwd=[^&#]*/gi, '').replace(/[\\?&]+$/, '');
    }
    const key = normalizeAlbumCompareKey(u);
    if (!key || seen.has(key)) continue;
    seen.add(key);
    out.push({ album: u, pwd: itemPwd || '' });
  }
  return out;
}

function normalizeActiveAlbumsSelectionList(rawAlbums, fallbackAlbum, fallbackPwd) {
  const out = [];
  const seen = new Set();
  const pushItem = (u, p) => {
    const cleanUrl = String(u || '').trim();
    if (!cleanUrl || cleanUrl.toLowerCase() === 'demo') return;
    let cleanPwd = String(p || '').trim();
    const qp = cleanUrl.match(/[\\?&]pwd=([a-zA-Z0-9]{4})/i);
    let finalUrl = cleanUrl;
    if (!cleanPwd && qp) cleanPwd = qp[1];
    if (finalUrl.toLowerCase().includes('pan.baidu.com')) {
      finalUrl = finalUrl.replace(/[\\?&]pwd=[^&#]*/gi, '').replace(/[\\?&]+$/, '');
    }
    const key = normalizeAlbumCompareKey(finalUrl);
    if (!key || seen.has(key)) return;
    seen.add(key);
    out.push({ album: finalUrl, pwd: cleanPwd });
  };
  if (Array.isArray(rawAlbums)) {
    for (const entry of rawAlbums) {
      if (typeof entry === 'string') {
        parseAlbumEntriesFromText(entry, '').forEach(x => pushItem(x.album, x.pwd));
      } else if (entry && typeof entry === 'object') {
        pushItem(entry.album || entry.url || '', entry.pwd || '');
      }
    }
  }
  if (!out.length && fallbackAlbum && String(fallbackAlbum).trim().toLowerCase() !== 'demo') {
    parseAlbumEntriesFromText(String(fallbackAlbum), String(fallbackPwd || '')).forEach(x => pushItem(x.album, x.pwd));
  }
  return out;
}

function resolveDisplayTitleForUrl(url, pwd) {
  const key = normalizeAlbumCompareKey(url);
  if (activeAlbumTitlesMap && typeof activeAlbumTitlesMap === 'object') {
    for (const [k, v] of Object.entries(activeAlbumTitlesMap)) {
      if (normalizeAlbumCompareKey(k) === key && !isGenericOrUrlAlbumName(v, url)) {
        return String(v).trim();
      }
    }
  }
  const saved = (savedAlbumsList || []).find(x => normalizeAlbumCompareKey(x.album) === key);
  if (saved && !isGenericOrUrlAlbumName(saved.name, url)) {
    return String(saved.name).trim();
  }
  const urlPath = String(url || '').split('?')[0].replace(/\\/+$/, '');
  const slug = urlPath.split('/').filter(Boolean).pop() || '';
  const shortUrl = String(url || '').replace(/^https?:\\/\\//i, '');
  return slug || shortUrl || 'Album';
}

function renderActiveAlbumsBar() {
  const bar = document.getElementById('active-albums-bar');
  if (!bar) return;
  if (!activeAlbumsSelection.length) {
    bar.innerHTML = '';
    bar.classList.add('hidden');
    return;
  }
  bar.classList.remove('hidden');
  const closeSvg = `<svg class="m3-icon-sm" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M19 6.41L17.59 5 12 10.59 6.41 5 5 6.41 10.59 12 5 17.59 6.41 19 12 13.41 17.59 19 19 17.59 13.41 12z"/></svg>`;
  const countBadge = `<span class="active-albums-count">${escapeHtml(t('lbl_active_albums', {count: activeAlbumsSelection.length}))}</span>`;
  const chipsHtml = activeAlbumsSelection.map((entry, idx) => {
    const isBaidu = detectServiceFromUrl(entry.album) === 'baidupan';
    const iconSvg = `<span class="saved-album-service-icon" style="width:16px;height:16px;margin-top:0;">${isBaidu ? baiduPanSvg : googlePhotosSvg}</span>`;
    const title = resolveDisplayTitleForUrl(entry.album, entry.pwd);
    const pwdSuffix = (isBaidu && entry.pwd) ? ` (${escapeHtml(entry.pwd)})` : '';
    return `<span class="active-album-chip" title="${escapeHtml(entry.album)}">${iconSvg}<span class="active-album-chip-text">${escapeHtml(title)}${pwdSuffix}</span><button type="button" class="chip-remove-btn" aria-label="Remove" onclick="removeActiveAlbumChip(${idx})">${closeSvg}</button></span>`;
  }).join('');
  bar.innerHTML = countBadge + chipsHtml;
}

function buildAlbumsSettingsPayload() {
  const isBaidu = (activeTargetEdition === 'baidupan');
  const albums = isBaidu
    ? activeAlbumsSelection.map(x => ({ album: x.album, pwd: x.pwd || '' }))
    : activeAlbumsSelection.map(x => x.album);
  const first = activeAlbumsSelection[0] || null;
  return {
    albums,
    album: first ? first.album : '',
    pwd: (isBaidu && first) ? (first.pwd || '') : ''
  };
}

async function persistActiveAlbumsSelection(toastMessage) {
  if (selectedTarget === 'all') return;
  const ap = buildAlbumsSettingsPayload();
  const payload = {
    target: selectedTarget,
    albums: ap.albums,
    album: ap.albums.length ? ap.album : 'demo',
    pwd: ap.pwd
  };
  try {
    const res = await fetch('/api/settings', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(payload)
    });
    const data = await res.json();
    activeAlbumsLocalDirty = false;
    if (res.ok && data.ok) {
      if (toastMessage) showToast(toastMessage);
      setTimeout(() => fetchStatus(false), 500);
      setTimeout(() => fetchStatus(false), 2000);
    } else if (res.status === 403 && data.locked) {
      const lockedTarget = data.target || selectedTarget;
      fetchStatus(false, false);
      if (lockedTarget && lockedTarget !== 'self' && lockedTarget !== 'all') {
        openPeerAuthModal(lockedTarget, true);
      }
    } else {
      showToast((data && data.error) || 'Failed to update albums', true);
    }
  } catch (err) {
    activeAlbumsLocalDirty = false;
    showToast('Network error updating albums', true);
  }
}

async function addAlbumFromInput() {
  if (selectedTarget === 'all') return;
  autoExtractBaiduPwd();
  const albumEl = document.getElementById('cfg-album');
  const pwdEl = document.getElementById('cfg-pwd');
  const rawAlbum = albumEl ? albumEl.value.trim() : '';
  const rawPwd = pwdEl ? pwdEl.value.trim() : '';
  if (!rawAlbum) {
    showToast(t('msg_enter_album_url'), true);
    if (albumEl && typeof albumEl.focus === 'function') albumEl.focus();
    return;
  }
  const entries = parseAlbumEntriesFromText(rawAlbum, rawPwd);
  if (!entries.length) {
    showToast(t('msg_enter_album_url'), true);
    return;
  }
  const targetSvcLabel = (activeTargetEdition === 'baidupan') ? 'Baidu Pan' : 'Google Photos';
  for (const item of entries) {
    if (!isAlbumCompatibleWithTarget(item.album, '')) {
      showToast(t('msg_same_service_only', {service: targetSvcLabel}), true);
      return;
    }
    const key = normalizeAlbumCompareKey(item.album);
    const existingIdx = activeAlbumsSelection.findIndex(x => normalizeAlbumCompareKey(x.album) === key);
    if (existingIdx >= 0) {
      if (item.pwd && !activeAlbumsSelection[existingIdx].pwd) {
        activeAlbumsSelection[existingIdx].pwd = item.pwd;
      }
    } else {
      activeAlbumsSelection.push({ album: item.album, pwd: item.pwd || '' });
    }
  }
  activeAlbumsLocalDirty = true;
  if (albumEl) albumEl.value = '';
  if (pwdEl) pwdEl.value = '';
  renderActiveAlbumsBar();
  renderSavedAlbums(savedAlbumsList, lastActiveAlbumUrl, lastActiveAlbumTitle, activeAlbumsSelection, activeAlbumTitlesMap);
  await persistActiveAlbumsSelection(t('msg_album_added', {count: activeAlbumsSelection.length}));
}

async function removeActiveAlbumChip(idx) {
  if (idx < 0 || idx >= activeAlbumsSelection.length) return;
  activeAlbumsSelection.splice(idx, 1);
  activeAlbumsLocalDirty = true;
  renderActiveAlbumsBar();
  renderSavedAlbums(savedAlbumsList, lastActiveAlbumUrl, lastActiveAlbumTitle, activeAlbumsSelection, activeAlbumTitlesMap);
  await persistActiveAlbumsSelection(t('msg_album_removed', {count: activeAlbumsSelection.length}));
}

function renderSavedAlbums(list, currentAlbum, currentTitle, activeAlbumsList, titlesMap) {
  savedAlbumsList = Array.isArray(list) ? list : [];
  if (typeof currentAlbum === 'string') lastActiveAlbumUrl = currentAlbum;
  if (typeof currentTitle === 'string') lastActiveAlbumTitle = currentTitle;
  if (titlesMap && typeof titlesMap === 'object') {
    activeAlbumTitlesMap = Object.assign({}, activeAlbumTitlesMap, titlesMap);
  }
  if (Array.isArray(activeAlbumsList)) {
    activeAlbumsSelection = normalizeActiveAlbumsSelectionList(activeAlbumsList, '', '');
  } else if (!activeAlbumsSelection.length && lastActiveAlbumUrl && lastActiveAlbumUrl !== 'demo') {
    activeAlbumsSelection = normalizeActiveAlbumsSelectionList(null, lastActiveAlbumUrl, '');
  }

  const badgeEl = document.getElementById('active-album-title-badge');
  if (badgeEl) {
    if (activeAlbumsSelection.length > 1) {
      const activeIsBaidu = (activeTargetEdition === 'baidupan');
      const activeSvg = activeIsBaidu ? baiduPanSvg : googlePhotosSvg;
      const multiLabel = (lastActiveAlbumTitle && !isGenericOrUrlAlbumName(lastActiveAlbumTitle, lastActiveAlbumUrl))
        ? lastActiveAlbumTitle
        : t('badge_multi_active', {count: activeAlbumsSelection.length});
      badgeEl.innerHTML = `<span class="active-badge-inner"><span class="saved-album-service-icon" style="width:16px;height:16px;margin-top:0;">${activeSvg}</span><span class="active-badge-text">${escapeHtml(multiLabel)}</span></span>`;
      badgeEl.classList.remove('hidden');
    } else if (lastActiveAlbumTitle && lastActiveAlbumUrl && lastActiveAlbumUrl !== 'demo' && !isGenericOrUrlAlbumName(lastActiveAlbumTitle, lastActiveAlbumUrl)) {
      const activeIsBaidu = lastActiveAlbumUrl.toLowerCase().includes('pan.baidu.com');
      const activeSvg = activeIsBaidu ? baiduPanSvg : googlePhotosSvg;
      badgeEl.innerHTML = `<span class="active-badge-inner"><span class="saved-album-service-icon" style="width:16px;height:16px;margin-top:0;">${activeSvg}</span><span class="active-badge-text">${escapeHtml(lastActiveAlbumTitle)}</span></span>`;
      badgeEl.classList.remove('hidden');
    } else {
      badgeEl.classList.add('hidden');
    }
  }

  const container = document.getElementById('saved-albums-list');
  if (!container) return;
  if (!savedAlbumsList.length) {
    container.innerHTML = `<div style="font-size:0.82rem; color:var(--md-sys-color-on-surface-variant); grid-column:1/-1;">${escapeHtml(t('saved_albums_empty'))}</div>`;
    return;
  }

  const activeKeys = new Set(activeAlbumsSelection.map(x => normalizeAlbumCompareKey(x.album)).filter(Boolean));
  const normCurKey = normalizeAlbumCompareKey(lastActiveAlbumUrl || '');
  const closeSvg = `<svg class="m3-icon-sm" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M19 6.41L17.59 5 12 10.59 6.41 5 5 6.41 10.59 12 5 17.59 6.41 19 12 13.41 17.59 19 19 17.59 13.41 12z"/></svg>`;

  container.innerHTML = savedAlbumsList.map(item => {
    const id = escapeHtml(item.id || item.album || '');
    const url = String(item.album || '');
    const pwd = String(item.pwd || '');
    const isBaidu = item.edition === 'baidupan' || url.toLowerCase().includes('pan.baidu.com');
    const svcLabel = isBaidu ? 'Baidu Pan' : 'Google Photos';
    const iconSvg = `<span class="saved-album-service-icon" title="${svcLabel}">${isBaidu ? baiduPanSvg : googlePhotosSvg}</span>`;
    const shortUrl = url.replace(/^https?:\\/\\//i, '');
    const itemKey = normalizeAlbumCompareKey(url);
    const isCurrent = Boolean(itemKey && (activeKeys.has(itemKey) || (normCurKey && itemKey === normCurKey)));
    const resolvedTitle = resolveDisplayTitleForUrl(url, pwd);
    const titleFromMap = (activeAlbumTitlesMap && Object.entries(activeAlbumTitlesMap).find(([k, v]) => normalizeAlbumCompareKey(k) === itemKey && !isGenericOrUrlAlbumName(v, url)))?.[1] || '';
    const titleInfo = formatSavedAlbumTitle(item, isCurrent, titleFromMap || (activeAlbumsSelection.length <= 1 ? lastActiveAlbumTitle : resolvedTitle));
    const displayTitle = titleInfo.title;
    const pwdTag = pwd ? ` • pwd: ${escapeHtml(pwd)}` : '';
    const subLine = titleInfo.hasNamedTitle ? `${escapeHtml(shortUrl)}${pwdTag}` : `${svcLabel} • ${escapeHtml(shortUrl)}${pwdTag}`;
    const activeBadge = isCurrent
      ? `<span class="badge active" style="font-size:0.72rem; padding:3px 9px;"><span class="status-dot" aria-hidden="true"></span>${escapeHtml(t('badge_saved_active'))}</span>`
      : `<button type="button" class="tonal saved-use-btn" onclick="toggleSavedAlbum(event, '${id}')">${escapeHtml(t('btn_add_saved_album'))}</button>`;
    return `<div class="saved-album-pill ${isCurrent ? 'active' : ''}" role="button" tabindex="0" onclick="toggleSavedAlbum(event, '${id}')" onkeydown="if(event.key==='Enter'||event.key===' '){event.preventDefault();toggleSavedAlbum(event, '${id}');}">
      <div class="saved-album-info">
        <div class="saved-album-title" title="${escapeHtml(svcLabel + ': ' + displayTitle)}">${iconSvg}<span class="saved-album-title-text">${escapeHtml(displayTitle)}</span></div>
        <div class="saved-album-meta" title="${escapeHtml(url)}">${subLine}</div>
      </div>
      <div class="saved-album-actions">
        ${activeBadge}
        <button type="button" class="icon-remove-btn" aria-label="Remove saved link" title="Remove" onclick="deleteSavedAlbum(event, '${id}')">${closeSvg}</button>
      </div>
    </div>`;
  }).join('');
}

async function toggleSavedAlbum(ev, entryId) {
  if (ev) ev.stopPropagation();
  if (selectedTarget === 'all') return;
  const entry = savedAlbumsList.find(x => (x.id || x.album) === entryId);
  if (!entry) return;
  const targetSvcLabel = (activeTargetEdition === 'baidupan') ? 'Baidu Pan' : 'Google Photos';
  if (!isAlbumCompatibleWithTarget(entry.album, entry.edition)) {
    showToast(t('msg_same_service_only', {service: targetSvcLabel}), true);
    return;
  }
  const parsed = parseAlbumEntriesFromText(entry.album || '', entry.pwd || '')[0] || { album: entry.album || '', pwd: entry.pwd || '' };
  const key = normalizeAlbumCompareKey(parsed.album);
  const idx = activeAlbumsSelection.findIndex(x => normalizeAlbumCompareKey(x.album) === key);
  let msg = '';
  if (idx >= 0) {
    activeAlbumsSelection.splice(idx, 1);
    msg = t('msg_album_removed', {count: activeAlbumsSelection.length});
  } else {
    activeAlbumsSelection.push({ album: parsed.album, pwd: parsed.pwd || '' });
    msg = t('msg_album_added', {count: activeAlbumsSelection.length});
  }
  activeAlbumsLocalDirty = true;
  renderActiveAlbumsBar();
  renderSavedAlbums(savedAlbumsList, lastActiveAlbumUrl, lastActiveAlbumTitle, activeAlbumsSelection, activeAlbumTitlesMap);
  await persistActiveAlbumsSelection(msg);
}

async function applySavedAlbum(ev, entryId) {
  return toggleSavedAlbum(ev, entryId);
}

async function deleteSavedAlbum(ev, entryId) {
  if (ev) ev.stopPropagation();
  const res = await fetch('/api/action', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({action: 'delete_saved_album', album: entryId, target: selectedTarget})
  });
  const data = await res.json();
  if (res.ok && data.ok) {
    savedAlbumsList = savedAlbumsList.filter(x => (x.id || x.album) !== entryId);
    renderSavedAlbums(savedAlbumsList, lastActiveAlbumUrl, lastActiveAlbumTitle);
    showToast(data.message || 'Removed saved link');
    fetchStatus(false);
  } else {
    showToast(data.error || 'Failed to remove link', true);
  }
}

function autoExtractBaiduPwd() {
  const albumEl = document.getElementById('cfg-album');
  const pwdEl = document.getElementById('cfg-pwd');
  if (!albumEl || !pwdEl) return;
  const raw = albumEl.value || '';
  const m = raw.match(/[?&]pwd=([a-zA-Z0-9]{4})/) || raw.match(/(?:提取码|密码|pwd)\\s*[:：=]?\\s*([a-zA-Z0-9]{4})/i);
  if (m && !pwdEl.value.trim()) {
    pwdEl.value = m[1];
  }
}

function setLanguage(lang, syncSelectors = true, userPicked = false) {
  if (!I18N[lang]) lang = 'en';
  currentLang = lang;
  localStorage.setItem('frame_lang', lang);
  if (userPicked) {
    localStorage.setItem('frame_lang_user_set', '1');
  }
  document.documentElement.lang = lang;
  if (syncSelectors) {
    ['login-lang-select', 'header-lang-select', 'cfg-language', 'cfg-webframe-language'].forEach(id => {
      const el = document.getElementById(id);
      if (el && el.value !== lang) el.value = lang;
    });
  }
  if (userPicked && !document.getElementById('app-view')?.classList.contains('hidden')) {
    updateWebFrameLanguageLive(lang);
  }
  document.querySelectorAll('[data-i18n]').forEach(el => {
    const key = el.getAttribute('data-i18n');
    el.textContent = t(key);
  });
  document.querySelectorAll('[data-i18n-html]').forEach(el => {
    const key = el.getAttribute('data-i18n-html');
    el.innerHTML = t(key);
  });
  document.querySelectorAll('[data-i18n-placeholder]').forEach(el => {
    const key = el.getAttribute('data-i18n-placeholder');
    el.setAttribute('placeholder', t(key));
  });
  const desktopTabs = document.getElementById('desktop-m3-tabs');
  if (desktopTabs) desktopTabs.setAttribute('aria-label', t('nav_sections_aria'));
  const mobNav = document.getElementById('mobile-bottom-nav');
  if (mobNav) mobNav.setAttribute('aria-label', t('nav_sections_aria'));
  const wfSw = document.getElementById('sw-webframe-power');
  if (wfSw) wfSw.setAttribute('aria-label', t('lbl_webframe_switch'));

  updateThemeSwitches();
  if (lastStatusSnapshot) {
    renderStatusSnapshot(lastStatusSnapshot);
  }
  if (fleetNodes && fleetNodes.length > 0) {
    renderFleetBar(fleetNodes);
  } else {
    updateFleetCardVisibility();
    updateDynamicFormVisibility();
  }
  renderActiveAlbumsBar();
  renderSavedAlbums(savedAlbumsList, lastActiveAlbumUrl, lastActiveAlbumTitle, activeAlbumsSelection, activeAlbumTitlesMap);
}

function renderFleetBar(nodes) {
  fleetNodes = Array.isArray(nodes) ? nodes : [];
  const grid = document.getElementById('fleet-nodes-grid');
  const banner = document.getElementById('active-target-banner');
  const appView = document.getElementById('app-view');
  if (!grid) return;

  const multiFrame = fleetNodes.length > 1;
  const onlineNodes = fleetNodes.filter(n => n.online !== false);
  const lockedOnlineNodes = onlineNodes.filter(n => !n.is_self && Boolean(n.locked));
  const unlockedOnlineNodes = onlineNodes.filter(n => n.is_self || !n.locked);
  const selfNode = fleetNodes.find(n => n.is_self) || fleetNodes[0] || {};
  if (selectedTarget === 'all' && hasLoadedFleetOnce && fleetNodes.length <= 1) {
    setSelectedTarget('self', true);
  } else if (selectedTarget !== 'all' && selectedTarget !== 'self') {
    const curNode = fleetNodes.find(n => n.id === selectedTarget);
    if (fleetNodes.some(n => n.is_self && n.id === selectedTarget)) {
      setSelectedTarget('self', true);
    } else if (curNode && !curNode.is_self && curNode.locked) {
      setSelectedTarget('self', true);
    }
  }

  const closeSvg = `<svg class="m3-icon-sm" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M19 6.41L17.59 5 12 10.59 6.41 5 5 6.41 10.59 12 5 17.59 6.41 19 12 13.41 17.59 19 19 17.59 13.41 12z"/></svg>`;
  const lockSvg = `<svg class="m3-icon-sm" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><path fill="currentColor" d="M18 8h-1V6c0-2.76-2.24-5-5-5S7 3.24 7 6v2H6c-1.1 0-2 .9-2 2v10c0 1.1.9 2 2 2h12c1.1 0 2-.9 2-2V10c0-1.1-.9-2-2-2zm-6 9c-1.1 0-2-.9-2-2s.9-2 2-2 2 .9 2 2-.9 2-2 2zm3.1-9H8.9V6c0-1.71 1.39-3.1 3.1-3.1s3.1 1.39 3.1 3.1v2z"/></svg>`;
  const allColors = resolveAccentColors(ALL_FRAMES_ACCENT);
  let activeColors = resolveAccentColors(FRAME_ACCENTS[0]);
  if (selectedTarget === 'all') activeColors = allColors;

  let html = '';
  let peerColorIdx = 0;
  const curKey = (selectedTarget === 'self' || selectedTarget === selfNode.id) ? 'self' : selectedTarget;
  fleetNodes.forEach((node, nodeIdx) => {
    const swatch = node.is_self
      ? FRAME_ACCENTS[0]
      : FRAME_ACCENTS[1 + (peerColorIdx++ % (FRAME_ACCENTS.length - 1))];
    const pillColors = resolveAccentColors(swatch);
    const targetKey = node.is_self ? 'self' : node.id;
    const isSelected = (curKey === targetKey);
    if (isSelected) activeColors = pillColors;
    const isLocked = (!node.is_self && Boolean(node.locked));
    const isOffline = (node.online === false);
    const statusDotColor = isOffline ? '#D9534F' : (isLocked ? pillColors.border : (node.is_night_mode ? '#D49B38' : (node.is_paused ? '#8E8E93' : '#30A46C')));
    const platLabel = node.platform === 'android_tv' ? 'Android TV' : 'Linux';
    const edLabel = node.edition === 'baidupan' ? 'Baidu' : 'Google';
    const selfTag = node.is_self ? `<span class="fleet-self-tag" style="color:${multiFrame ? pillColors.text : 'var(--md-sys-color-accent-text)'};">${escapeHtml(t('fleet_this_frame'))}</span>` : '';
    const lockBadge = isLocked ? `<span class="fleet-lock-badge">${lockSvg}<span>${escapeHtml(t('fleet_locked_badge'))}</span></span>` : '';
    const hostTitle = escapeHtml(node.mdns_hostname || node.ip || node.id);
    const mediaSummary = isLocked
      ? escapeHtml(t('fleet_locked_sub'))
      : (isOffline
          ? 'Offline'
          : `${node.is_demo_mode ? 'Demo • ' : ''}${node.photo_count ?? 0} items • ${escapeHtml(node.landscape_mode || 'collage')}`);
    const idAttr = escapeHtml(node.id);
    const keyAttr = escapeHtml(targetKey);
    let primary = '';
    if (isLocked) {
      primary = `<button type="button" class="primary btn-sm" onclick="openPeerAuthModal('${idAttr}', false)">${lockSvg}<span class="btn-label">${escapeHtml(t('btn_unlock_peer'))}</span></button>`;
    } else if (isSelected) {
      primary = `<span class="fleet-current-chip">${escapeHtml(t('badge_controlling_now'))}</span>`;
    } else if (!isOffline) {
      primary = `<button type="button" class="tonal btn-sm" onclick="controlFrame('${keyAttr}')"><span class="btn-label">${escapeHtml(t('btn_control_frame'))}</span></button>`;
    }
    const removeBtn = (!node.is_self)
      ? `<button type="button" class="outlined btn-sm" aria-label="${escapeHtml(t('btn_remove_frame'))} ${hostTitle}" onclick="removePeer(event, '${idAttr}')">${closeSvg}<span class="btn-label">${escapeHtml(t('btn_remove_frame'))}</span></button>`
      : '';
    const pillAccentAttr = multiFrame ? ` data-accented="true" style="--pill-accent:${pillColors.text}; --pill-border:${pillColors.border}; --pill-tint:${pillColors.tint};"` : '';
    html += `<div class="fleet-pill fleet-row ${isSelected ? 'selected' : ''} ${isLocked ? 'locked' : ''}"${pillAccentAttr}>
      <div class="fleet-pill-top">
        <span style="display:inline-flex; align-items:center; gap:7px; min-width:0;">${multiFrame ? `<span class="frame-badge" aria-hidden="true">${String.fromCharCode(65 + (nodeIdx % 26))}</span>` : ''}<span class="status-dot" aria-hidden="true" style="color:${statusDotColor}"></span><span class="fleet-host-wrap"><span class="fleet-host">${hostTitle}</span>${selfTag}</span></span>
        ${lockBadge}
      </div>
      <div class="fleet-pill-meta"><span class="meta-line">${escapeHtml(node.ip)}:${node.port || 8080}</span><span class="meta-line">${platLabel} (${edLabel}) • v${escapeHtml(node.app_version || '1.0')}</span></div>
      <div class="fleet-pill-sub">${mediaSummary}</div>
      <div class="fleet-row-actions">${primary}${removeBtn}</div>
    </div>`;
  });
  grid.innerHTML = html;

  let bannerText = '';
  if (selectedTarget === 'all') {
    bannerText = lockedOnlineNodes.length > 0
      ? t('target_controlling_all_locked', {unlocked: unlockedOnlineNodes.length, locked: lockedOnlineNodes.length})
      : t('target_controlling_all', {count: onlineNodes.length});
  } else if (selectedTarget === 'self' || selectedTarget === selfNode.id) {
    const selfPort = selfNode.port || 8080;
    const selfPortSuffix = selfPort !== 8080 ? `:${selfPort}` : '';
    bannerText = t('target_controlling_self', {
      host: (selfNode.mdns_hostname || 'photoframe.local') + selfPortSuffix,
      ip: (selfNode.ip || '127.0.0.1') + `:${selfPort}`
    });
  } else {
    const peer = fleetNodes.find(n => n.id === selectedTarget) || {};
    const peerPort = peer.port || 8080;
    const peerPortSuffix = peerPort !== 8080 ? `:${peerPort}` : '';
    bannerText = t('target_controlling_peer', {
      host: (peer.mdns_hostname || selectedTarget) + peerPortSuffix,
      ip: peer.ip ? `${peer.ip}:${peerPort}` : selectedTarget
    });
  }
  if (banner) {
    banner.textContent = bannerText;
    banner.classList.toggle('hidden', !multiFrame || manageMode);
  }

  if (multiFrame) {
    if (appView) {
      appView.setAttribute('data-fleet-tied', 'true');
      if (appView.style && typeof appView.style.setProperty === 'function') {
        appView.style.setProperty('--active-frame-accent', activeColors.text);
        appView.style.setProperty('--active-frame-border', activeColors.border);
        appView.style.setProperty('--active-frame-tint', activeColors.tint);
      }
    }
    if (banner) banner.setAttribute('data-tied', 'true');
  } else {
    if (appView) {
      appView.removeAttribute('data-fleet-tied');
      if (appView.style && typeof appView.style.removeProperty === 'function') {
        appView.style.removeProperty('--active-frame-accent');
        appView.style.removeProperty('--active-frame-border');
        appView.style.removeProperty('--active-frame-tint');
      }
    }
    if (banner) banner.removeAttribute('data-tied');
  }

  updateFleetCardVisibility();
  updateDynamicFormVisibility();
}

function updateDynamicFormVisibility() {
  const isAll = (selectedTarget === 'all');
  const showBaiduPwd = !isAll && (activeTargetEdition === 'baidupan');
  const isTvTarget = !isAll && (activeTargetPlatform === 'android_tv');
  const hasTvInFleet = isTvTarget || (Array.isArray(fleetNodes) && fleetNodes.some(n => n.platform === 'android_tv'));
  const multiFrame = Array.isArray(fleetNodes) && fleetNodes.length > 1;

  const bcastNote = document.getElementById('broadcast-settings-note');
  if (bcastNote) bcastNote.classList.toggle('hidden', !isAll);

  const albumGroup = document.getElementById('group-album');
  if (albumGroup) albumGroup.classList.toggle('hidden', isAll);
  const albumLbl = document.getElementById('lbl-album-dynamic');
  if (albumLbl) {
    const albLblKey = (activeTargetEdition === 'baidupan') ? 'lbl_album_baidu' : 'lbl_album';
    albumLbl.setAttribute('data-i18n', albLblKey);
    albumLbl.textContent = t(albLblKey);
  }
  const albumInput = document.getElementById('cfg-album');
  if (albumInput) {
    albumInput.disabled = isAll;
    const albPhKey = (activeTargetEdition === 'baidupan') ? 'ph_album_baidu' : 'ph_album';
    albumInput.setAttribute('data-i18n-placeholder', albPhKey);
    albumInput.setAttribute('placeholder', t(albPhKey));
  }
  const addAlbumBtn = document.getElementById('btn-add-album');
  if (addAlbumBtn) addAlbumBtn.disabled = isAll;

  const pwdGroup = document.getElementById('group-pwd');
  if (pwdGroup) pwdGroup.classList.toggle('hidden', !showBaiduPwd);
  const pwdInput = document.getElementById('cfg-pwd');
  if (pwdInput) pwdInput.disabled = !showBaiduPwd;

  const savedGroup = document.getElementById('group-saved-albums');
  if (savedGroup) savedGroup.classList.toggle('hidden', isAll);

  const devGroup = document.getElementById('group-device-name');
  if (devGroup) devGroup.classList.toggle('hidden', isAll);
  const devInput = document.getElementById('cfg-device-name');
  if (devInput) devInput.disabled = isAll;

  const rotGroup = document.getElementById('group-rotate');
  if (rotGroup) rotGroup.classList.toggle('hidden', isAll);
  const rotInput = document.getElementById('cfg-rotate');
  if (rotInput) rotInput.disabled = isAll;

  const tzGroup = document.getElementById('group-timezone');
  if (tzGroup) tzGroup.classList.toggle('hidden', isAll);
  const tzInput = document.getElementById('cfg-timezone');
  if (tzInput) tzInput.disabled = isAll;

  const apkCard = document.getElementById('card-apk-update');
  if (apkCard) apkCard.classList.toggle('hidden', false);
  const upUrlInput = document.getElementById('cfg-update-url');
  if (upUrlInput) upUrlInput.classList.toggle('hidden', !isTvTarget);
  const lblUpUrl = document.getElementById('lbl-update-url');
  if (lblUpUrl) {
    const lblKey = isAll ? 'lbl_update_broadcast' : (isTvTarget ? 'lbl_update_url' : 'lbl_update_git');
    lblUpUrl.setAttribute('data-i18n', lblKey);
    lblUpUrl.textContent = t(lblKey);
  }
  const btnCheckUp = document.getElementById('btn-check-update');
  const btnCheckUpLbl = document.getElementById('btn-check-update-label');
  if (btnCheckUpLbl) {
    const btnKey = isAll ? 'btn_push_update_all' : (isTvTarget ? 'btn_check_update' : 'btn_check_update_git');
    btnCheckUpLbl.setAttribute('data-i18n', btnKey);
    btnCheckUpLbl.textContent = t(btnKey);
  }
  const btnPushAll = document.getElementById('btn-push-update-all');
  if (btnPushAll) btnPushAll.classList.toggle('hidden', isAll || !multiFrame);
  const apkUploadGrp = document.getElementById('group-apk-upload');
  if (apkUploadGrp) apkUploadGrp.classList.toggle('hidden', !(isTvTarget || (isAll && hasTvInFleet)));

  const fleetCardEl = document.getElementById('fleet-card');
  if (fleetCardEl) fleetCardEl.classList.toggle('hidden', !manageMode);
  const pwCardEl = document.getElementById('card-password');
  if (pwCardEl) pwCardEl.classList.toggle('hidden', manageMode);

  const wfUrlGroup = document.getElementById('group-webframe-url');
  if (wfUrlGroup) wfUrlGroup.classList.toggle('hidden', isAll);
  const btnOpenWf = document.getElementById('btn-open-webframe');
  if (btnOpenWf) btnOpenWf.classList.toggle('hidden', isAll);

  const logBox = document.getElementById('log-box');
  if (logBox) logBox.classList.toggle('hidden', isAll);
  const btnRefreshLog = document.getElementById('btn-refresh-log');
  if (btnRefreshLog) btnRefreshLog.classList.toggle('hidden', isAll);

  const sysCard = document.getElementById('card-system-control');
  if (sysCard) sysCard.classList.toggle('hidden', isAll || manageMode);
  const btnExit = document.getElementById('btn-exit-app');
  if (btnExit) btnExit.disabled = isAll || portalExitedOffline;
  const wfCard = document.getElementById('webframe-card');
  if (wfCard) wfCard.classList.toggle('hidden', isAll || manageMode);
  const statsGrid = document.getElementById('stats-grid');
  if (statsGrid) statsGrid.classList.toggle('hidden', isAll);
  const hmCard = document.getElementById('timeline-heatmap-card');
  if (hmCard) hmCard.classList.toggle('hidden', isAll);
  const adminNote = document.getElementById('broadcast-admin-note');
  if (adminNote) adminNote.classList.toggle('hidden', !isAll || manageMode);

  const pwNote = document.getElementById('broadcast-pw-note');
  if (pwNote) pwNote.classList.toggle('hidden', !isAll);
  const pwForm = document.getElementById('pw-form');
  if (pwForm) pwForm.classList.toggle('hidden', isAll);
  ['pw-current', 'pw-new', 'pw-confirm'].forEach(id => {
    const el = document.getElementById(id);
    if (el) {
      el.disabled = isAll;
      if (isAll) el.value = '';
    }
  });
  const btnSavePw = document.getElementById('btn-save-pw');
  if (btnSavePw) btnSavePw.disabled = isAll;
  if (isAll) {
    const pwBanner = document.getElementById('pw-confirm-banner');
    if (pwBanner) pwBanner.style.display = 'none';
  }
  const defPwBanner = document.getElementById('default-pw-banner');
  if (defPwBanner) defPwBanner.classList.toggle('hidden', !lastIsDefaultPassword || isAll);
}

function applySettingsToForm(cfg) {
  if (!cfg || typeof cfg !== 'object') return;
  if (cfg.album_titles && typeof cfg.album_titles === 'object') {
    activeAlbumTitlesMap = Object.assign({}, activeAlbumTitlesMap, cfg.album_titles);
  }
  activeAlbumsSelection = normalizeActiveAlbumsSelectionList(cfg.albums, cfg.album || '', cfg.pwd || '');
  activeAlbumsLocalDirty = false;
  renderActiveAlbumsBar();
  const albumEl = document.getElementById('cfg-album');
  if (albumEl) albumEl.value = '';
  const pwdEl = document.getElementById('cfg-pwd');
  if (pwdEl) pwdEl.value = '';
  const devEl = document.getElementById('cfg-device-name');
  if (devEl) devEl.value = cfg.device_name || '';
  const langEl = document.getElementById('cfg-language');
  if (langEl) langEl.value = cfg.language || currentLang || 'en';
  const wfLangEl = document.getElementById('cfg-webframe-language');
  if (wfLangEl) wfLangEl.value = cfg.language || currentLang || 'en';
  const layEl = document.getElementById('cfg-layout');
  if (layEl) layEl.value = cfg.landscape_mode || 'collage';
  const durEl = document.getElementById('cfg-duration');
  if (durEl) durEl.value = cfg.duration ?? 15;
  const transEl = document.getElementById('cfg-transition');
  if (transEl) transEl.value = cfg.transition || 'none';
  const vidEl = document.getElementById('cfg-videos');
  if (vidEl) vidEl.value = cfg.videos || 'play';
  const maxVidEl = document.getElementById('cfg-max-vid');
  if (maxVidEl) maxVidEl.value = cfg.max_video_seconds ?? 20;
  const vidAudioEl = document.getElementById('cfg-video-audio');
  if (vidAudioEl) {
    vidAudioEl.checked = (cfg.video_audio !== undefined)
      ? Boolean(cfg.video_audio)
      : (activeTargetPlatform === 'android_tv');
  }
  const vidVolEl = document.getElementById('cfg-video-volume');
  const vidVol = (cfg.video_volume !== undefined && cfg.video_volume !== null) ? Number(cfg.video_volume) : 30;
  if (vidVolEl) vidVolEl.value = String(Math.max(0, Math.min(100, isNaN(vidVol) ? 30 : Math.round(vidVol))));
  syncVideoVolumeLabel(vidVolEl ? vidVolEl.value : 30);
  syncVideoAudioFieldsVisibility();
  const fitEl = document.getElementById('cfg-fit');
  if (fitEl) fitEl.value = cfg.fit || 'contain-blur';
  const rotEl = document.getElementById('cfg-rotate');
  if (rotEl) rotEl.value = String(cfg.rotate ?? 0);
  const refEl = document.getElementById('cfg-refresh');
  if (refEl) refEl.value = cfg.refresh_hours ?? 12;
  const shufEl = document.getElementById('cfg-shuffle');
  if (shufEl) shufEl.checked = Boolean(cfg.shuffle);
  const charEnEl = document.getElementById('cfg-char-anim-enabled');
  if (charEnEl) charEnEl.checked = Boolean(cfg.character_anim_enabled);
  applyCharAnimStylesToUi(cfg.character_anim_styles);
  syncCharAnimFieldsVisibility();
  const nightEnEl = document.getElementById('cfg-night-enabled');
  if (nightEnEl) nightEnEl.checked = Boolean(cfg.night_mode_enabled);
  const nightStartEl = document.getElementById('cfg-night-start');
  if (nightStartEl) nightStartEl.value = cfg.night_start || '22:00';
  const nightEndEl = document.getElementById('cfg-night-end');
  if (nightEndEl) nightEndEl.value = cfg.night_end || '06:00';
  syncNightFieldsVisibility();
  updateTimezoneAutoLabel(cfg.detected_timezone || '', cfg.effective_timezone || '');
  const tzEl = document.getElementById('cfg-timezone');
  if (tzEl) {
    const tzVal = (cfg.timezone && String(cfg.timezone).trim()) ? String(cfg.timezone).trim() : 'auto';
    ensureTimezoneOptionExists(tzVal);
    tzEl.value = tzVal;
  }
  const upUrlEl = document.getElementById('cfg-update-url');
  if (upUrlEl) upUrlEl.value = cfg.update_url || '';
  const wfProfEl = document.getElementById('cfg-webframe-profile');
  if (wfProfEl && cfg.web_frame_profile) wfProfEl.value = cfg.web_frame_profile;
  const wCityEl = document.getElementById('cfg-weather-city');
  if (wCityEl && cfg.weather_city !== undefined) wCityEl.value = cfg.weather_city || '';
  const wUnitEl = document.getElementById('cfg-weather-unit');
  if (wUnitEl && cfg.weather_unit) wUnitEl.value = cfg.weather_unit;
  const wfScaleEl = document.getElementById('cfg-webframe-scale');
  if (wfScaleEl && cfg.web_frame_overlay_scale) wfScaleEl.value = cfg.web_frame_overlay_scale;
  const vpnOnlyEl = document.getElementById('cfg-vpn-only-admin');
  if (vpnOnlyEl) vpnOnlyEl.checked = Boolean(cfg.vpn_only_admin);
}

function controlFrame(key) {
  selectFleetTarget(key);
  if (key === 'self' || selectedTarget === key) switchPortalTab('control');
}

function selectFleetTarget(target) {
  const node = (target === 'self')
    ? fleetNodes.find(n => n.is_self)
    : fleetNodes.find(n => (n.is_self ? 'self' : n.id) === target || n.id === target);
  if (node && !node.is_self && node.locked) {
    openPeerAuthModal(node.id, true);
    return;
  }
  const nextTarget = (node && node.is_self) ? 'self' : (target || 'self');
  manageMode = false;
  setSelectedTarget(nextTarget, true);
  formPopulated = false;

  if (nextTarget === 'all') {
    const selfNode = fleetNodes.find(n => n.is_self) || {};
    activeTargetEdition = selfNode.edition || activeTargetEdition || 'gphotos';
    activeTargetPlatform = selfNode.platform || activeTargetPlatform || 'linux';
  } else if (node) {
    activeTargetEdition = node.edition || activeTargetEdition || 'gphotos';
    activeTargetPlatform = node.platform || activeTargetPlatform || 'linux';
  }

  renderFleetBar(fleetNodes);

  if (node && nextTarget !== 'all') {
    renderStatusSnapshot(Object.assign({}, node, {
      lan_ip: node.ip,
      web_port: node.port
    }));
    if (settingsCacheByTarget[nextTarget]) {
      applySettingsToForm(settingsCacheByTarget[nextTarget]);
    } else {
      const albumEl = document.getElementById('cfg-album');
      if (albumEl) albumEl.value = '';
      const pwdEl = document.getElementById('cfg-pwd');
      if (pwdEl) pwdEl.value = '';
      const devEl = document.getElementById('cfg-device-name');
      if (devEl) devEl.value = node.device_name || '';
      const layEl = document.getElementById('cfg-layout');
      if (layEl && node.landscape_mode) layEl.value = node.landscape_mode;
      const durEl = document.getElementById('cfg-duration');
      if (durEl && node.slide_duration !== undefined) durEl.value = node.slide_duration;
      const rotEl = document.getElementById('cfg-rotate');
      if (rotEl && node.rotation !== undefined) rotEl.value = String(node.rotation);
      const nightEnEl = document.getElementById('cfg-night-enabled');
      if (nightEnEl && node.night_mode_enabled !== undefined) nightEnEl.checked = Boolean(node.night_mode_enabled);
      const nightStartEl = document.getElementById('cfg-night-start');
      if (nightStartEl && node.night_start) nightStartEl.value = node.night_start;
      const nightEndEl = document.getElementById('cfg-night-end');
      if (nightEndEl && node.night_end) nightEndEl.value = node.night_end;
      syncNightFieldsVisibility();
      updateTimezoneAutoLabel(node.detected_timezone || '', node.effective_timezone || '');
      const tzEl = document.getElementById('cfg-timezone');
      if (tzEl) {
        const tzVal = (node.timezone && String(node.timezone).trim()) ? String(node.timezone).trim() : 'auto';
        ensureTimezoneOptionExists(tzVal);
        tzEl.value = tzVal;
      }
      const wfProfEl = document.getElementById('cfg-webframe-profile');
      if (wfProfEl && node.web_frame_profile) wfProfEl.value = node.web_frame_profile;
      const vidAudioEl = document.getElementById('cfg-video-audio');
      if (vidAudioEl) {
        vidAudioEl.checked = (node.video_audio !== undefined)
          ? Boolean(node.video_audio)
          : (node.platform === 'android_tv');
      }
      const vidVolEl = document.getElementById('cfg-video-volume');
      const nodeVol = (node.video_volume !== undefined && node.video_volume !== null) ? Number(node.video_volume) : 30;
      if (vidVolEl) vidVolEl.value = String(Math.max(0, Math.min(100, isNaN(nodeVol) ? 30 : Math.round(nodeVol))));
      syncVideoVolumeLabel(vidVolEl ? vidVolEl.value : 30);
      syncVideoAudioFieldsVisibility();
      const charEnEl = document.getElementById('cfg-char-anim-enabled');
      if (charEnEl && node.character_anim_enabled !== undefined) {
        charEnEl.checked = Boolean(node.character_anim_enabled);
      }
      if (node.character_anim_styles !== undefined) {
        applyCharAnimStylesToUi(node.character_anim_styles);
      }
      syncCharAnimFieldsVisibility();
      renderSavedAlbums([], '', '');
    }
    const logBox = document.getElementById('log-box');
    if (logBox) logBox.textContent = 'Loading...';
  }

  fetchStatus(true, false);
}

async function scanFleetNodes() {
  const btn = document.getElementById('btn-scan-fleet');
  if (btn) btn.disabled = true;
  try {
    await fetchStatus(false, true);
    showToast('LAN scan complete');
  } finally {
    if (btn) btn.disabled = false;
  }
}

function toggleAddPeerRow() {
  const row = document.getElementById('add-peer-row');
  if (!row) return;
  row.classList.toggle('hidden');
  if (!row.classList.contains('hidden')) {
    document.getElementById('add-peer-input')?.focus();
  }
}

async function addManualPeer() {
  const inp = document.getElementById('add-peer-input');
  const host = (inp?.value || '').trim();
  if (!host) return;
  const res = await fetch('/api/fleet/add_peer', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({host})
  });
  const data = await res.json();
  if (res.ok && data.ok) {
    if (inp) inp.value = '';
    document.getElementById('add-peer-row')?.classList.add('hidden');
    if (data.fleet) renderFleetBar(data.fleet);
    if (data.requires_password || (data.node && data.node.locked)) {
      if (data.node && data.node.id) {
        openPeerAuthModal(data.node.id, true);
      }
    } else {
      if (data.node && data.node.id && !data.node.is_self) {
        selectFleetTarget(data.node.id);
      }
      showToast(data.message || 'Frame connected');
    }
  } else {
    showToast(data.error || 'Could not reach frame', true);
  }
}

async function removePeer(ev, targetId) {
  ev.stopPropagation();
  const res = await fetch('/api/fleet/remove_peer', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({target: targetId})
  });
  const data = await res.json();
  if (res.ok && data.ok) {
    if (selectedTarget === targetId) setSelectedTarget('self', true);
    if (data.fleet) renderFleetBar(data.fleet);
  }
}

function renderStatusSnapshot(st) {
  lastStatusSnapshot = st;
  if (st.is_night_mode) {
    setBadgeContent('state-badge', 'badge night', t('badge_night'));
    setBtnLabel('btn-wake-sleep', t('btn_wake_now'));
  } else if (st.is_paused) {
    setBadgeContent('state-badge', 'badge', t('badge_paused'));
    setBtnLabel('btn-wake-sleep', t('btn_sleep_now'));
  } else {
    setBadgeContent('state-badge', 'badge active', t('badge_active'));
    setBtnLabel('btn-wake-sleep', t('btn_sleep_now'));
  }

  const titlePrefix = (!st.is_demo_mode && st.album_title) ? `${st.album_title} • ` : '';
  const modePrefix = st.is_demo_mode ? 'Demo: ' : titlePrefix;
  document.getElementById('stat-album').textContent = t('stat_items_fmt', {
    prefix: modePrefix,
    photos: st.photo_count,
    videos: st.video_count
  });
  document.getElementById('stat-layout').textContent = `${st.landscape_mode} (${st.slide_duration}s)`;
  const effTz = st.effective_timezone || st.detected_timezone || '';
  const tzSuffix = effTz ? ` (${effTz})` : '';
  document.getElementById('stat-night').textContent = st.night_mode_enabled ? `${st.night_start} – ${st.night_end}${tzSuffix}` : t('stat_night_disabled');
  updateTimezoneAutoLabel(st.detected_timezone || '', st.effective_timezone || '');
  document.getElementById('stat-display').textContent = `${st.canvas_w}×${st.canvas_h} @ ${st.rotation}°`;

  const hdrHostBadge = document.getElementById('header-host-badge');
  if (hdrHostBadge && st.mdns_hostname) {
    hdrHostBadge.textContent = st.mdns_hostname;
  }
  const hdrVerBadge = document.getElementById('header-version-badge');
  if (hdrVerBadge && st.app_version) {
    hdrVerBadge.textContent = `v${st.app_version} (Build #${st.app_version_code ?? 1})`;
  }
  const verBadge = document.getElementById('stat-app-version');
  if (verBadge && st.app_version) {
    const shaSuffix = st.app_sha256 ? ` • ${st.app_sha256}` : '';
    verBadge.textContent = `v${st.app_version} (Build #${st.app_version_code ?? 1}${shaSuffix})`;
  }
  const upStatus = document.getElementById('stat-update-status');
  if (upStatus && st.update_status) {
    upStatus.textContent = st.update_status;
  }

  const wfEnabled = Boolean(st.web_frame_enabled);
  const wfClients = st.web_frame_clients || 0;
  const wfPaused = Boolean(st.web_frame_paused);
  const wfNight = Boolean(st.web_frame_night_mode);
  if (wfEnabled) {
    if (wfNight) {
      setBadgeContent('webframe-state-badge', 'badge night', `ON • ${t('badge_night')} (${wfClients})`);
    } else if (wfPaused) {
      setBadgeContent('webframe-state-badge', 'badge', `ON • ${t('badge_paused')} (${wfClients})`);
    } else {
      setBadgeContent('webframe-state-badge', 'badge active', `ON (/frame • ${wfClients})`);
    }
  } else {
    setBadgeContent('webframe-state-badge', 'badge', 'OFF');
  }
  const wfNightBtn = document.getElementById('btn-wf-night');
  if (wfNightBtn) {
    setBtnLabel(wfNightBtn, wfNight ? t('btn_wake_now') : t('btn_sleep_now'));
  }
  const wfSw = document.getElementById('sw-webframe-power');
  if (wfSw) {
    wfSw.selected = wfEnabled;
    if (wfEnabled) wfSw.setAttribute('selected', '');
    else wfSw.removeAttribute('selected');
    wfSw.setAttribute('aria-checked', String(wfEnabled));
  }
  const wfBtn = document.getElementById('btn-webframe-toggle');
  if (wfBtn) {
    setBtnLabel(wfBtn, wfEnabled ? t('btn_wf_turn_off') : t('btn_wf_turn_on'));
    wfBtn.className = wfEnabled ? 'danger' : 'primary';
  }

  const wfHost = st.lan_ip && st.lan_ip !== '127.0.0.1' ? st.lan_ip : (window.location.hostname || 'localhost');
  const activeNode = (selectedTarget === 'self' ? fleetNodes.find(n => n.is_self) : fleetNodes.find(n => n.id === selectedTarget)) || {};
  const wfPort = st.web_port || activeNode.port || window.location.port || 8080;
  const wfPathLink = document.getElementById('webframe-path-link');
  if (wfPathLink) {
    wfPathLink.href = `http://${wfHost}:${wfPort}/frame`;
    wfPathLink.textContent = `http://${wfHost}:${wfPort}/frame`;
  }
  const wfProfSel = document.getElementById('cfg-webframe-profile');
  if (wfProfSel && st.web_frame_profile) {
    wfProfSel.value = st.web_frame_profile;
  }

  recentRefreshing = Boolean(st.recent_mode_refreshing);
  recentCountdownCount = Number(st.recent_mode_count || 0);
  const rem = Number(st.recent_mode_remaining_sec || 0);
  recentCountdownEndMs = (st.recent_mode_active && rem > 0) ? (Date.now() + rem * 1000) : 0;
  updateRecentStreamUI();
  renderTimelineHeatmap(st.timeline_heatmap || null);
}

let lastSelectedHeatmapBucket = null;

function selectHeatmapBucket(label, total, shown, plays) {
  lastSelectedHeatmapBucket = label;
  const detailEl = document.getElementById('heatmap-detail-text');
  if (!detailEl) return;
  const pct = total > 0 ? Math.round((shown / total) * 100) : 0;
  detailEl.textContent = t('hm_bucket_detail_fmt', {
    period: label,
    shown: shown,
    total: total,
    pct: pct,
    plays: plays
  });
}

function computeHeatTier(shown, plays, total, maxPlays) {
  if (!shown || shown <= 0) return 0;
  const cov = total > 0 ? (shown / total) : 0;
  const rel = maxPlays > 0 ? (plays / maxPlays) : 0;
  const score = Math.max(cov, rel);
  if (score >= 0.72) return 4;
  if (score >= 0.42) return 3;
  if (score >= 0.18) return 2;
  return 1;
}

function renderTimelineHeatmap(hm) {
  const spanEl = document.getElementById('stat-hm-span');
  const datedEl = document.getElementById('stat-hm-dated');
  const shownEl = document.getElementById('stat-hm-shown');
  const playsEl = document.getElementById('stat-hm-plays');
  const badgeEl = document.getElementById('heatmap-coverage-badge');
  const trackEl = document.getElementById('heatmap-bars-track');
  const axisStart = document.getElementById('heatmap-axis-start');
  const axisMid = document.getElementById('heatmap-axis-mid');
  const axisEnd = document.getElementById('heatmap-axis-end');
  const detailEl = document.getElementById('heatmap-detail-text');
  const bucketCntEl = document.getElementById('heatmap-bucket-count');
  const matrixSec = document.getElementById('heatmap-matrix-section');
  const matrixWrap = document.getElementById('heatmap-matrix-wrap');
  if (!trackEl) return;

  if (!hm || typeof hm !== 'object' || !Array.isArray(hm.buckets) || hm.buckets.length === 0) {
    const tot = (hm && hm.total_library) ? Number(hm.total_library) : 0;
    const shn = (hm && hm.shown_unique) ? Number(hm.shown_unique) : 0;
    const pls = (hm && hm.total_plays) ? Number(hm.total_plays) : 0;
    if (spanEl) spanEl.textContent = '—';
    if (datedEl) datedEl.textContent = tot > 0 ? `0 / ${tot}` : '0';
    if (shownEl) shownEl.textContent = tot > 0 ? `${shn} / ${tot}` : String(shn);
    if (playsEl) playsEl.textContent = String(pls);
    if (badgeEl) badgeEl.textContent = tot > 0 ? `${Math.round((shn / tot) * 100)}%` : '0%';
    trackEl.innerHTML = `<div style="width:100%; text-align:center; align-self:center; font-size:0.84rem; color:var(--md-sys-color-on-surface-variant);">${escapeHtml(t('hm_empty_library'))}</div>`;
    if (axisStart) axisStart.textContent = '—';
    if (axisMid) axisMid.textContent = '—';
    if (axisEnd) axisEnd.textContent = '—';
    if (bucketCntEl) bucketCntEl.textContent = '';
    if (matrixSec) matrixSec.classList.add('hidden');
    return;
  }

  const totalLib = Number(hm.total_library || 0);
  const datedCnt = Number(hm.dated_count || 0);
  const undatedCnt = Number(hm.undated_count || 0);
  const shownUnique = Number(hm.shown_unique || 0);
  const totalPlays = Number(hm.total_plays || 0);
  const covPct = totalLib > 0 ? Math.min(100, Math.round((shownUnique / totalLib) * 100)) : 0;

  if (spanEl) {
    spanEl.textContent = (hm.earliest_date && hm.latest_date)
      ? `${hm.earliest_date} → ${hm.latest_date}`
      : '—';
  }
  if (datedEl) {
    datedEl.textContent = undatedCnt > 0
      ? t('hm_undated_fmt', {dated: datedCnt, undated: undatedCnt})
      : `${datedCnt}`;
  }
  if (shownEl) shownEl.textContent = `${shownUnique} / ${totalLib} (${covPct}%)`;
  if (playsEl) playsEl.textContent = `${totalPlays}`;
  if (badgeEl) {
    badgeEl.textContent = `${covPct}%`;
    badgeEl.className = covPct > 0 ? 'badge active' : 'badge';
  }

  const buckets = hm.buckets;
  let maxTotal = 1;
  let maxPlays = 1;
  let activeBuckets = 0;
  for (const b of buckets) {
    const bt = Number(b.total || 0);
    const bp = Number(b.plays || 0);
    if (bt > maxTotal) maxTotal = bt;
    if (bp > maxPlays) maxPlays = bp;
    if (bt > 0) activeBuckets++;
  }
  if (bucketCntEl) {
    bucketCntEl.textContent = `${activeBuckets} / ${buckets.length} ${hm.granularity === 'year' ? 'yrs' : 'mos'}`;
  }

  const barsHtml = buckets.map(b => {
    const lbl = String(b.label || '');
    const tot = Number(b.total || 0);
    const shn = Number(b.shown || 0);
    const pls = Number(b.plays || 0);
    if (tot <= 0) {
      return `<div class="heatmap-bar-col empty-bucket" title="${escapeHtml(lbl)}: 0"><div class="heatmap-bar-lib" style="height:4px;"></div></div>`;
    }
    const libHeightPct = Math.max(12, Math.round((Math.sqrt(tot) / Math.sqrt(maxTotal)) * 100));
    const shownRatio = Math.min(1, shn / tot);
    const shownHeightPct = shn > 0 ? Math.max(22, Math.round(shownRatio * 100)) : 0;
    const tier = computeHeatTier(shn, pls, tot, maxPlays);
    const pct = Math.round(shownRatio * 100);
    const tip = t('hm_bucket_detail_fmt', {period: lbl, shown: shn, total: tot, pct: pct, plays: pls});
    const safeLbl = escapeHtml(lbl);
    return `<div class="heatmap-bar-col" tabindex="0" role="button" aria-label="${escapeHtml(tip)}" title="${escapeHtml(tip)}" onmouseenter="selectHeatmapBucket('${safeLbl}', ${tot}, ${shn}, ${pls})" onfocus="selectHeatmapBucket('${safeLbl}', ${tot}, ${shn}, ${pls})" onclick="selectHeatmapBucket('${safeLbl}', ${tot}, ${shn}, ${pls})">
      <div class="heatmap-bar-lib" style="height:${libHeightPct}%;">
        <div class="heatmap-bar-shown heatmap-heat-${tier}" style="height:${shownHeightPct}%;"></div>
      </div>
    </div>`;
  }).join('');
  trackEl.innerHTML = barsHtml;

  if (axisStart) axisStart.textContent = buckets[0]?.label || '';
  if (axisMid) axisMid.textContent = buckets[Math.floor(buckets.length / 2)]?.label || '';
  if (axisEnd) axisEnd.textContent = buckets[buckets.length - 1]?.label || '';

  if (lastSelectedHeatmapBucket) {
    const found = buckets.find(b => b.label === lastSelectedHeatmapBucket);
    if (found) {
      selectHeatmapBucket(found.label, Number(found.total || 0), Number(found.shown || 0), Number(found.plays || 0));
    }
  } else if (detailEl) {
    const latestShown = [...buckets].reverse().find(b => Number(b.shown || 0) > 0);
    if (latestShown) {
      selectHeatmapBucket(latestShown.label, Number(latestShown.total || 0), Number(latestShown.shown || 0), Number(latestShown.plays || 0));
    } else {
      detailEl.textContent = t('hm_hover_hint');
    }
  }

  if (matrixSec && matrixWrap) {
    if (hm.granularity === 'month') {
      const byYearMonth = {};
      const yearsSet = new Set();
      for (const b of buckets) {
        const parts = String(b.label || '').split('-');
        if (parts.length === 2) {
          const yr = parts[0];
          const mo = parseInt(parts[1], 10);
          yearsSet.add(yr);
          if (!byYearMonth[yr]) byYearMonth[yr] = {};
          byYearMonth[yr][mo] = b;
        }
      }
      const years = Array.from(yearsSet).sort().reverse();
      if (years.length > 0) {
        matrixSec.classList.remove('hidden');
        let tbl = `<table class="heatmap-matrix-table"><thead><tr><th class="yr-col">Year</th>`;
        for (let m = 1; m <= 12; m++) {
          tbl += `<th>${String(m).padStart(2, '0')}</th>`;
        }
        tbl += `</tr></thead><tbody>`;
        for (const yr of years) {
          tbl += `<tr><th class="yr-col">${escapeHtml(yr)}</th>`;
          for (let m = 1; m <= 12; m++) {
            const b = byYearMonth[yr] && byYearMonth[yr][m];
            const tot = b ? Number(b.total || 0) : 0;
            const shn = b ? Number(b.shown || 0) : 0;
            const pls = b ? Number(b.plays || 0) : 0;
            const lbl = `${yr}-${String(m).padStart(2, '0')}`;
            if (tot <= 0) {
              tbl += `<td class="heatmap-cell cell-none" title="${escapeHtml(lbl)}: 0">·</td>`;
            } else {
              const tier = computeHeatTier(shn, pls, tot, maxPlays);
              const cls = tier > 0 ? `cell-h${tier}` : 'cell-unshown';
              const pct = Math.round((shn / tot) * 100);
              const tip = t('hm_bucket_detail_fmt', {period: lbl, shown: shn, total: tot, pct: pct, plays: pls});
              const cellText = shn > 0 ? `${shn}/${tot}` : `${tot}`;
              tbl += `<td class="heatmap-cell ${cls}" tabindex="0" title="${escapeHtml(tip)}" onmouseenter="selectHeatmapBucket('${escapeHtml(lbl)}', ${tot}, ${shn}, ${pls})" onclick="selectHeatmapBucket('${escapeHtml(lbl)}', ${tot}, ${shn}, ${pls})">${escapeHtml(cellText)}</td>`;
            }
          }
          tbl += `</tr>`;
        }
        tbl += `</tbody></table>`;
        matrixWrap.innerHTML = tbl;
      } else {
        matrixSec.classList.add('hidden');
      }
    } else {
      matrixSec.classList.add('hidden');
    }
  }
}

async function toggleWebFramePower() {
  const wfEnabled = Boolean(lastStatusSnapshot && lastStatusSnapshot.web_frame_enabled);
  const action = wfEnabled ? 'web_frame_off' : 'web_frame_on';
  await sendAction(action);
}

function onWebFrameSwitchChange(el) {
  const wantOn = Boolean(el && el.selected);
  sendAction(wantOn ? 'web_frame_on' : 'web_frame_off');
}

function onWebFrameSwitchFallbackClick(ev, el) {
  if (window.customElements && window.customElements.get('md-switch')) return;
  if (ev) ev.preventDefault();
  toggleWebFramePower();
}

function onWebFrameSwitchFallbackKey(ev, el) {
  if (window.customElements && window.customElements.get('md-switch')) return;
  if (ev.key === ' ' || ev.key === 'Enter') {
    ev.preventDefault();
    toggleWebFramePower();
  }
}

async function updateWebFrameProfileLive(profileVal) {
  try {
    const res = await fetch('/api/settings', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({target: selectedTarget, web_frame_profile: profileVal})
    });
    const data = await res.json();
    if (res.ok && data.ok) {
      const labelMap = {auto: 'Auto (Smart Match)', hd: '1080p HD', legacy: '768p Standard'};
      showToast(`Web Viewer picture quality set to ${labelMap[profileVal] || profileVal}`);
      fetchStatus(false);
    }
  } catch (e) {}
}

async function updateWebFrameWeatherLive() {
  const cityVal = (document.getElementById('cfg-weather-city')?.value || '').trim();
  const unitVal = document.getElementById('cfg-weather-unit')?.value || 'auto';
  try {
    const res = await fetch('/api/settings', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        target: selectedTarget,
        weather_city: cityVal,
        weather_unit: unitVal
      })
    });
    const data = await res.json();
    if (res.ok && data.ok) {
      showToast(`Web Viewer weather updated (${cityVal || 'Auto IP'} · ${unitVal})`);
      fetchStatus(false);
    }
  } catch (e) {}
}

async function updateWebFrameScaleLive(scaleVal) {
  try {
    const res = await fetch('/api/settings', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        target: selectedTarget,
        web_frame_overlay_scale: scaleVal || 'medium'
      })
    });
    const data = await res.json();
    if (res.ok && data.ok) {
      const labelMap = {small: 'Small (0.75×)', medium: 'Medium (1.0×)', large: 'Large (1.35×)'};
      showToast(`Clock & Weather tile size set to ${labelMap[scaleVal] || scaleVal}`);
      fetchStatus(false);
    }
  } catch (e) {}
}

async function updateWebFrameLanguageLive(langVal) {
  try {
    const res = await fetch('/api/settings', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        target: selectedTarget,
        language: langVal
      })
    });
    const data = await res.json();
    if (res.ok && data.ok) {
      fetchStatus(false);
    }
  } catch (e) {}
}

async function updateWebFrameVpnOnlyLive(enabledVal) {
  try {
    const res = await fetch('/api/settings', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        target: selectedTarget,
        vpn_only_admin: Boolean(enabledVal)
      })
    });
    const data = await res.json();
    if (res.ok && data.ok) {
      showToast(enabledVal ? 'VPN-Only Admin Access enabled (Wi-Fi redirected to /frame)' : 'VPN-Only Admin Access disabled');
      fetchStatus(false);
    }
  } catch (e) {}
}

function openWebFrameViewer() {
  const wfEnabled = Boolean(lastStatusSnapshot && lastStatusSnapshot.web_frame_enabled);
  if (!wfEnabled) {
    showToast('Enable the Web Slideshow Viewer first to launch /frame', true);
    return;
  }
  const wfHost = (lastStatusSnapshot && lastStatusSnapshot.lan_ip && lastStatusSnapshot.lan_ip !== '127.0.0.1')
    ? lastStatusSnapshot.lan_ip
    : (window.location.hostname || 'localhost');
  const activeNode = (selectedTarget === 'self' ? fleetNodes.find(n => n.is_self) : fleetNodes.find(n => n.id === selectedTarget)) || {};
  const wfPort = (lastStatusSnapshot && lastStatusSnapshot.web_port) || activeNode.port || window.location.port || 8080;
  window.open(`http://${wfHost}:${wfPort}/frame`, '_blank');
}

function showToast(msg, isError = false) {
  const tEl = document.getElementById('toast');
  if (!tEl) return;
  tEl.textContent = msg;
  tEl.style.borderColor = isError ? 'var(--md-sys-color-error)' : 'var(--md-sys-color-success)';
  tEl.style.display = 'block';
  clearTimeout(window._toastTimer);
  window._toastTimer = setTimeout(() => { tEl.style.display = 'none'; }, 4500);
}

function showInlineBanner(elId, msg, isError = false) {
  const el = document.getElementById(elId);
  if (!el) return;
  el.textContent = msg;
  el.className = isError ? 'confirm-banner error' : 'confirm-banner';
  el.style.display = 'block';
  clearTimeout(el._hideTimer);
  el._hideTimer = setTimeout(() => { el.style.display = 'none'; }, 7000);
}

function markPortalOfflineUI(bannerMsg) {
  setBadgeContent('state-badge', 'badge offline', t('badge_offline'));
  if (bannerMsg) {
    const el = document.getElementById('system-confirm-banner');
    if (el) {
      clearTimeout(el._hideTimer);
      el.textContent = bannerMsg;
      el.className = 'confirm-banner';
      el.style.display = 'block';
    }
  }
  const exitBtn = document.getElementById('btn-exit-app');
  if (exitBtn && portalExitedOffline) {
    exitBtn.disabled = true;
  }
}

async function fetchStatus(populateForm = false, triggerScan = false) {
  const requestedTarget = selectedTarget || 'self';
  if (statusAbortCtrl) {
    try { statusAbortCtrl.abort(); } catch (e) {}
  }
  const abortCtrl = (typeof AbortController === 'function') ? new AbortController() : null;
  statusAbortCtrl = abortCtrl;
  const mySeq = ++statusReqSeq;
  scheduleStatusPoll(5000);

  try {
    const q = new URLSearchParams();
    if (requestedTarget && requestedTarget !== 'self' && requestedTarget !== 'all') {
      q.set('target', requestedTarget);
    }
    if (triggerScan) q.set('scan', '1');
    const url = '/api/status' + (q.toString() ? `?${q.toString()}` : '');
    const res = abortCtrl ? await fetch(url, {signal: abortCtrl.signal}) : await fetch(url);
    const data = await res.json();
    if (mySeq !== statusReqSeq || selectedTarget !== requestedTarget) {
      return;
    }
    consecutiveStatusFailures = 0;
    if (portalExitedOffline) {
      portalExitedOffline = false;
      const exitBtn = document.getElementById('btn-exit-app');
      if (exitBtn) exitBtn.disabled = false;
      const sysBanner = document.getElementById('system-confirm-banner');
      if (sysBanner) sysBanner.style.display = 'none';
    }
    if (data.language && !portalLangInitialized && !localStorage.getItem('frame_lang_user_set')) {
      portalLangInitialized = true;
      setLanguage(data.language);
    } else {
      portalLangInitialized = true;
    }
    if (!data.authenticated) {
      document.getElementById('login-view').classList.remove('hidden');
      document.getElementById('app-view').classList.add('hidden');
      document.getElementById('default-pw-hint').classList.toggle('hidden', !data.is_default_password);
      return;
    }
    lastIsDefaultPassword = Boolean(data.is_default_password);
    document.getElementById('login-view').classList.add('hidden');
    document.getElementById('app-view').classList.remove('hidden');
    document.getElementById('default-pw-banner').classList.toggle('hidden', !lastIsDefaultPassword || selectedTarget === 'all');
    switchPortalTab(activeTab);

    const pendingLockedTarget = (data.target_locked && data.locked_target) ? data.locked_target : '';
    if (pendingLockedTarget) {
      setSelectedTarget('self', true);
      formPopulated = false;
    }

    if (data.fleet) {
      hasLoadedFleetOnce = true;
      renderFleetBar(data.fleet);
    } else {
      updateFleetCardVisibility();
    }

    if (data.target_unreachable && requestedTarget !== 'self' && requestedTarget !== 'all') {
      const knownInFleet = fleetNodes.some(n => n.id === requestedTarget);
      if (!knownInFleet) {
        setSelectedTarget('self', true);
        formPopulated = false;
        fetchStatus(true, false);
        return;
      }
      setBadgeContent('state-badge', 'badge offline', t('badge_offline'));
      return;
    }

    activeTargetEdition = data.target_edition || data.status?.edition || 'gphotos';
    activeTargetPlatform = data.target_platform || data.status?.platform || 'linux';
    updateDynamicFormVisibility();

    if (pendingLockedTarget) {
      openPeerAuthModal(pendingLockedTarget, true);
    }
    if (data.status) {
      renderStatusSnapshot(data.status);
    }
    document.getElementById('log-box').textContent = data.log_tail || '(No log entries)';
    const incomingTitles = data.status?.album_titles || data.settings?.album_titles;
    if (incomingTitles && typeof incomingTitles === 'object') {
      activeAlbumTitlesMap = Object.assign({}, activeAlbumTitlesMap, incomingTitles);
    }
    const rawServerAlbums = (data.settings && Array.isArray(data.settings.albums))
      ? data.settings.albums
      : (Array.isArray(data.status?.active_albums) ? data.status.active_albums : null);
    const serverActiveAlbums = normalizeActiveAlbumsSelectionList(
      rawServerAlbums,
      data.settings?.album || '',
      data.settings?.pwd || ''
    );
    if (!activeAlbumsLocalDirty && (data.settings || data.status)) {
      activeAlbumsSelection = serverActiveAlbums;
    }
    renderActiveAlbumsBar();
    if (data.settings && Array.isArray(data.settings.saved_albums)) {
      renderSavedAlbums(
        data.settings.saved_albums,
        data.settings.album || '',
        data.status?.album_title || data.settings?.album_title || '',
        activeAlbumsSelection,
        activeAlbumTitlesMap
      );
    }

    if (data.settings && !pendingLockedTarget) {
      const cacheKey = (requestedTarget === 'all' || requestedTarget === 'self') ? 'self' : requestedTarget;
      settingsCacheByTarget[cacheKey] = data.settings;
    }

    if (data.settings && (populateForm || !formPopulated)) {
      applySettingsToForm(data.settings);
      formPopulated = true;
    }
  } catch (err) {
    if ((err && err.name === 'AbortError') || mySeq !== statusReqSeq) {
      return;
    }
    consecutiveStatusFailures += 1;
    if (portalExitedOffline || consecutiveStatusFailures >= 2) {
      markPortalOfflineUI(portalExitedOffline ? t('msg_exited_offline') : null);
    }
    console.error(err);
  }
}

async function handleLogin(e) {
  e.preventDefault();
  const password = document.getElementById('login-password').value;
  const res = await fetch('/api/login', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({password})
  });
  const data = await res.json();
  if (res.ok && data.ok) {
    document.getElementById('login-password').value = '';
    formPopulated = false;
    fetchStatus(true);
    showToast(t('msg_signed_in'));
  } else {
    showToast(t('msg_invalid_pw'), true);
  }
}

async function handleLogout() {
  await fetch('/api/logout', {method: 'POST'});
  setSelectedTarget('self', true);
  formPopulated = false;
  fetchStatus(false);
}

async function sendAction(action) {
  const bodyObj = {action, target: selectedTarget};
  if (action === 'resync' && selectedTarget !== 'all') {
    autoExtractBaiduPwd();
    const albumEl = document.getElementById('cfg-album');
    const pwdEl = document.getElementById('cfg-pwd');
    if (albumEl && albumEl.value.trim()) {
      bodyObj.album = albumEl.value.trim();
    }
    if (pwdEl && pwdEl.value.trim()) {
      bodyObj.pwd = pwdEl.value.trim();
    }
  }
  const exitsThisPortal = (action === 'exit_app') && (!selectedTarget || selectedTarget === 'self' || selectedTarget === 'all');
  try {
    const res = await fetch('/api/action', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(bodyObj)
    });
    let data = {};
    try {
      data = await res.json();
    } catch (parseErr) {
      if (exitsThisPortal && res.ok) {
        data = {ok: true, message: t('msg_exited_offline')};
      } else {
        throw parseErr;
      }
    }
    if (res.ok && data.ok) {
      if (action === 'exit_app') {
        if (exitsThisPortal) {
          portalExitedOffline = true;
          showToast(t('msg_exited_offline'));
          markPortalOfflineUI(t('msg_exited_offline'));
        } else {
          showToast(data.message || t('msg_exited_offline'));
          showInlineBanner('system-confirm-banner', t('msg_exited_offline'), false);
          setTimeout(() => fetchStatus(false, true), 1100);
        }
      } else {
        showToast(data.message || 'Action executed');
        setTimeout(() => fetchStatus(false), 600);
        if (action === 'recent_5' || action === 'recent_10') {
          setTimeout(() => fetchStatus(false), 2200);
        }
      }
    } else if (res.status === 403 && data.locked) {
      const lockedTarget = data.target || selectedTarget;
      fetchStatus(false, false);
      if (lockedTarget && lockedTarget !== 'self' && lockedTarget !== 'all') {
        openPeerAuthModal(lockedTarget, true);
      }
    } else {
      const errMsg = data.error || 'Action failed';
      showToast(errMsg, true);
      if (action === 'exit_app') {
        showInlineBanner('system-confirm-banner', errMsg, true);
      }
    }
  } catch (err) {
    if (exitsThisPortal) {
      portalExitedOffline = true;
      showToast(t('msg_exited_offline'));
      markPortalOfflineUI(t('msg_exited_offline'));
    } else {
      const errMsg = (err && err.message) ? err.message : 'Network request failed';
      showToast(errMsg, true);
      if (action === 'exit_app') {
        showInlineBanner('system-confirm-banner', errMsg, true);
      }
    }
  }
}

function playDemoShowcase() {
  activeAlbumsSelection = [];
  activeAlbumsLocalDirty = false;
  const albumEl = document.getElementById('cfg-album');
  const pwdEl = document.getElementById('cfg-pwd');
  if (albumEl) albumEl.value = '';
  if (pwdEl) pwdEl.value = '';
  renderActiveAlbumsBar();
  renderSavedAlbums(savedAlbumsList, 'demo', '', [], activeAlbumTitlesMap);
  sendAction('demo');
}

function openPeerAuthModal(targetId, selectOnUnlock = true) {
  lastAuthModalTriggerEl = document.activeElement;
  pendingAuthTarget = targetId || '';
  pendingSelectOnUnlock = (selectOnUnlock !== false);
  const modal = document.getElementById('peer-auth-modal');
  const msgEl = document.getElementById('peer-auth-modal-msg');
  const pwEl = document.getElementById('peer-auth-password');
  const errEl = document.getElementById('peer-auth-error');
  const submitBtn = document.getElementById('btn-peer-auth-submit');
  const peer = fleetNodes.find(n => n.id === pendingAuthTarget) || {};
  const peerPort = peer.port || 8080;
  const host = peer.mdns_hostname || pendingAuthTarget || 'photoframe';
  const ip = peer.ip ? `${peer.ip}:${peerPort}` : pendingAuthTarget;
  if (msgEl) msgEl.textContent = t('peer_auth_desc', {host, ip});
  if (pwEl) pwEl.value = '';
  if (errEl) { errEl.textContent = ''; errEl.style.display = 'none'; }
  if (submitBtn) submitBtn.disabled = false;
  if (modal) {
    modal.classList.remove('hidden');
    if (pwEl && typeof pwEl.focus === 'function') pwEl.focus();
  }
}

function closePeerAuthModal() {
  const modal = document.getElementById('peer-auth-modal');
  if (modal) modal.classList.add('hidden');
  pendingAuthTarget = '';
  const errEl = document.getElementById('peer-auth-error');
  if (errEl) { errEl.textContent = ''; errEl.style.display = 'none'; }
  if (lastAuthModalTriggerEl && typeof lastAuthModalTriggerEl.focus === 'function') {
    try { lastAuthModalTriggerEl.focus(); } catch (e) {}
  }
}

async function submitPeerPassword(e) {
  if (e && e.preventDefault) e.preventDefault();
  const target = pendingAuthTarget;
  if (!target) {
    closePeerAuthModal();
    return;
  }
  const pwEl = document.getElementById('peer-auth-password');
  const errEl = document.getElementById('peer-auth-error');
  const submitBtn = document.getElementById('btn-peer-auth-submit');
  const password = pwEl ? pwEl.value : '';
  if (!password) {
    if (pwEl && typeof pwEl.focus === 'function') pwEl.focus();
    return;
  }
  if (submitBtn) submitBtn.disabled = true;
  if (errEl) { errEl.textContent = ''; errEl.style.display = 'none'; }
  try {
    const res = await fetch('/api/fleet/unlock_peer', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({target, password})
    });
    const data = await res.json();
    if (res.ok && data.ok) {
      const shouldSelect = pendingSelectOnUnlock;
      const unlockedTarget = data.target || target;
      closePeerAuthModal();
      showToast(t('msg_peer_unlocked'));
      if (data.fleet) renderFleetBar(data.fleet);
      if (shouldSelect && unlockedTarget) {
        selectFleetTarget(unlockedTarget);
      } else {
        fetchStatus(false, false);
      }
    } else {
      const errMsg = data.error || t('msg_invalid_pw');
      if (errEl) { errEl.textContent = errMsg; errEl.style.display = 'block'; }
      if (pwEl && typeof pwEl.focus === 'function') {
        pwEl.focus();
        if (typeof pwEl.select === 'function') pwEl.select();
      }
    }
  } catch (err) {
    if (errEl) { errEl.textContent = t('msg_invalid_pw'); errEl.style.display = 'block'; }
  } finally {
    if (submitBtn) submitBtn.disabled = false;
  }
}

function confirmExitFrame() {
  lastModalTriggerEl = document.activeElement;
  const modal = document.getElementById('exit-confirm-modal');
  const msgEl = document.getElementById('exit-modal-msg');
  const titleEl = document.getElementById('exit-modal-title');
  const cancelBtn = document.getElementById('btn-exit-cancel');
  const confirmBtn = document.getElementById('btn-exit-confirm');
  const promptKey = selectedTarget === 'all' ? 'confirm_exit_app_all' : 'confirm_exit_app';
  if (titleEl) setBtnLabel(titleEl, t('btn_exit_app'));
  if (msgEl) msgEl.textContent = t(promptKey);
  if (cancelBtn) setBtnLabel(cancelBtn, t('btn_cancel'));
  if (confirmBtn) {
    setBtnLabel(confirmBtn, t('btn_exit_app'));
    confirmBtn.disabled = false;
  }
  if (modal) {
    modal.classList.remove('hidden');
    if (cancelBtn) cancelBtn.focus();
  }
}

function closeExitModal() {
  const modal = document.getElementById('exit-confirm-modal');
  if (modal) {
    modal.classList.add('hidden');
  }
  if (lastModalTriggerEl && typeof lastModalTriggerEl.focus === 'function') {
    try { lastModalTriggerEl.focus(); } catch (e) {}
  }
}

async function executeConfirmedExit() {
  const confirmBtn = document.getElementById('btn-exit-confirm');
  if (confirmBtn) confirmBtn.disabled = true;
  closeExitModal();
  await sendAction('exit_app');
}

document.addEventListener('keydown', function(ev) {
  const authModal = document.getElementById('peer-auth-modal');
  if (authModal && !authModal.classList.contains('hidden')) {
    if (ev.key === 'Escape') {
      closePeerAuthModal();
      return;
    }
    if (ev.key === 'Tab') {
      const pwEl = document.getElementById('peer-auth-password');
      const cancelBtn = document.getElementById('btn-peer-auth-cancel');
      const submitBtn = document.getElementById('btn-peer-auth-submit');
      const focusables = [pwEl, cancelBtn, submitBtn].filter(el => el && !el.disabled);
      if (focusables.length >= 2) {
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        if (ev.shiftKey && document.activeElement === first) {
          ev.preventDefault();
          last.focus();
        } else if (!ev.shiftKey && document.activeElement === last) {
          ev.preventDefault();
          first.focus();
        }
      }
    }
    return;
  }
  const modal = document.getElementById('exit-confirm-modal');
  if (!modal || modal.classList.contains('hidden')) return;
  if (ev.key === 'Escape') {
    closeExitModal();
    return;
  }
  if (ev.key === 'Tab') {
    const cancelBtn = document.getElementById('btn-exit-cancel');
    const confirmBtn = document.getElementById('btn-exit-confirm');
    const focusables = [cancelBtn, confirmBtn].filter(el => el && !el.disabled);
    if (focusables.length === 2) {
      if (ev.shiftKey && document.activeElement === focusables[0]) {
        ev.preventDefault();
        focusables[1].focus();
      } else if (!ev.shiftKey && document.activeElement === focusables[1]) {
        ev.preventDefault();
        focusables[0].focus();
      }
    }
  }
});

const settingsFormEl = document.getElementById('settings-form');
if (settingsFormEl) {
  settingsFormEl.addEventListener('invalid', function() {
    const disc = document.getElementById('advanced-settings-disclosure');
    if (disc) disc.open = true;
  }, true);
}

async function saveSettings(e) {
  e.preventDefault();
  autoExtractBaiduPwd();
  const btn = document.getElementById('btn-save-settings');
  if (btn) {
    btn.disabled = true;
    setBtnLabel(btn, t('btn_saving_settings'));
  }
  const selectedLang = document.getElementById('cfg-language').value || currentLang || 'en';
  localStorage.setItem('frame_lang_user_set', '1');
  setLanguage(selectedLang);

  const isAll = (selectedTarget === 'all');
  const payload = {
    target: selectedTarget,
    language: selectedLang,
    landscape_mode: document.getElementById('cfg-layout').value,
    duration: parseFloat(document.getElementById('cfg-duration').value),
    transition: document.getElementById('cfg-transition').value,
    videos: document.getElementById('cfg-videos').value,
    max_video_seconds: parseFloat(document.getElementById('cfg-max-vid').value),
    video_audio: Boolean(document.getElementById('cfg-video-audio')?.checked),
    video_volume: Math.max(0, Math.min(100, parseInt(document.getElementById('cfg-video-volume')?.value || '30', 10) || 0)),
    fit: document.getElementById('cfg-fit').value,
    refresh_hours: parseFloat(document.getElementById('cfg-refresh').value),
    shuffle: document.getElementById('cfg-shuffle').checked,
    character_anim_enabled: Boolean(document.getElementById('cfg-char-anim-enabled')?.checked),
    character_anim_styles: getSelectedCharAnimStyles(),
    night_mode_enabled: document.getElementById('cfg-night-enabled').checked,
    night_start: document.getElementById('cfg-night-start').value,
    night_end: document.getElementById('cfg-night-end').value,
    web_frame_profile: document.getElementById('cfg-webframe-profile')?.value || 'auto',
    weather_city: (document.getElementById('cfg-weather-city')?.value || '').trim(),
    weather_unit: document.getElementById('cfg-weather-unit')?.value || 'auto',
    vpn_only_admin: Boolean(document.getElementById('cfg-vpn-only-admin')?.checked),
  };
  if (!isAll) {
    payload.timezone = document.getElementById('cfg-timezone')?.value || 'auto';
    const albumEl = document.getElementById('cfg-album');
    const pwdEl = document.getElementById('cfg-pwd');
    const rawAlbumInput = albumEl ? albumEl.value.trim() : '';
    const rawPwdInput = pwdEl ? pwdEl.value.trim() : '';
    if (rawAlbumInput) {
      const targetSvcLabel = (activeTargetEdition === 'baidupan') ? 'Baidu Pan' : 'Google Photos';
      if (rawAlbumInput.toLowerCase() === 'demo') {
        activeAlbumsSelection = [];
      } else {
        const pendingEntries = parseAlbumEntriesFromText(rawAlbumInput, rawPwdInput);
        for (const item of pendingEntries) {
          if (!isAlbumCompatibleWithTarget(item.album, '')) {
            if (btn) { setBtnLabel(btn, t('btn_save_settings')); btn.disabled = false; }
            showToast(t('msg_same_service_only', {service: targetSvcLabel}), true);
            return;
          }
          const key = normalizeAlbumCompareKey(item.album);
          const existingIdx = activeAlbumsSelection.findIndex(x => normalizeAlbumCompareKey(x.album) === key);
          if (existingIdx >= 0) {
            if (item.pwd && !activeAlbumsSelection[existingIdx].pwd) {
              activeAlbumsSelection[existingIdx].pwd = item.pwd;
            }
          } else {
            activeAlbumsSelection.push({ album: item.album, pwd: item.pwd || '' });
          }
        }
      }
      if (albumEl) albumEl.value = '';
      if (pwdEl) pwdEl.value = '';
      renderActiveAlbumsBar();
      renderSavedAlbums(savedAlbumsList, lastActiveAlbumUrl, lastActiveAlbumTitle, activeAlbumsSelection, activeAlbumTitlesMap);
    }
    const ap = buildAlbumsSettingsPayload();
    payload.albums = ap.albums;
    payload.album = ap.albums.length ? ap.album : 'demo';
    payload.pwd = ap.pwd;
    payload.device_name = (document.getElementById('cfg-device-name')?.value || '').trim();
    payload.rotate = parseInt(document.getElementById('cfg-rotate').value, 10);
    payload.update_url = (document.getElementById('cfg-update-url')?.value || '').trim();
  }
  try {
    const res = await fetch('/api/settings', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(payload)
    });
    const data = await res.json();
    activeAlbumsLocalDirty = false;
    if (res.ok && data.ok) {
      const nowStr = new Date().toLocaleTimeString();
      const albumDesc = (payload.albums && payload.albums.length > 1)
        ? t('badge_multi_active', {count: payload.albums.length})
        : ((payload.album && payload.album !== 'demo')
            ? t('msg_source_album', {album: payload.album})
            : t('msg_source_demo'));
      const confirmMsg = data.message && selectedTarget === 'all'
        ? data.message
        : t('msg_settings_saved_banner', {
            time: nowStr,
            source: albumDesc,
            layout: payload.landscape_mode,
            duration: payload.duration
          });
      showToast(data.message || t('btn_saved_settings'));
      showInlineBanner('settings-confirm-banner', confirmMsg, false);
      if (btn) {
        setBtnLabel(btn, t('btn_saved_settings'));
        setTimeout(() => { setBtnLabel(btn, t('btn_save_settings')); btn.disabled = false; }, 2500);
      }
      setTimeout(() => fetchStatus(true), 600);
    } else if (res.status === 403 && data.locked) {
      if (btn) { setBtnLabel(btn, t('btn_save_settings')); btn.disabled = false; }
      const lockedTarget = data.target || selectedTarget;
      fetchStatus(false, false);
      if (lockedTarget && lockedTarget !== 'self' && lockedTarget !== 'all') {
        openPeerAuthModal(lockedTarget, true);
      }
    } else {
      const errMsg = data.error || 'Failed to save settings';
      showToast(errMsg, true);
      showInlineBanner('settings-confirm-banner', errMsg, true);
      if (btn) { setBtnLabel(btn, t('btn_save_settings')); btn.disabled = false; }
    }
  } catch (err) {
    showToast('Network error while saving settings', true);
    showInlineBanner('settings-confirm-banner', 'Network error while saving settings', true);
    if (btn) { setBtnLabel(btn, t('btn_save_settings')); btn.disabled = false; }
  }
}

async function changePassword(e) {
  e.preventDefault();
  if (selectedTarget === 'all') {
    showToast(t('broadcast_pw_note'), true);
    showInlineBanner('pw-confirm-banner', t('broadcast_pw_note'), true);
    return;
  }
  const current_password = document.getElementById('pw-current').value;
  const new_password = document.getElementById('pw-new').value;
  const confirm_password = document.getElementById('pw-confirm').value;
  if (new_password !== confirm_password) {
    showToast(t('msg_pw_mismatch'), true);
    showInlineBanner('pw-confirm-banner', t('msg_pw_mismatch'), true);
    return;
  }
  const res = await fetch('/api/password', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({target: selectedTarget, current_password, new_password})
  });
  const data = await res.json();
  if (res.ok && data.ok) {
    document.getElementById('pw-form').reset();
    showToast(data.message || t('msg_pw_updated'));
    showInlineBanner('pw-confirm-banner', data.message || t('msg_pw_updated'), false);
    fetchStatus(false);
  } else if (res.status === 403 && data.locked) {
    const lockedTarget = data.target || selectedTarget;
    fetchStatus(false, false);
    if (lockedTarget && lockedTarget !== 'self' && lockedTarget !== 'all') {
      openPeerAuthModal(lockedTarget, true);
    }
  } else {
    const errMsg = data.error || 'Password update failed';
    showToast(errMsg, true);
    showInlineBanner('pw-confirm-banner', errMsg, true);
  }
}

async function checkUpdateNow(forceTarget) {
  const effTarget = forceTarget || selectedTarget;
  const isTvTarget = (effTarget !== 'all') && (activeTargetPlatform === 'android_tv');
  const urlVal = isTvTarget ? (document.getElementById('cfg-update-url')?.value || '').trim() : '';
  const res = await fetch('/api/action', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({target: effTarget, action: 'check_update', album: urlVal})
  });
  const data = await res.json();
  if (res.ok && data.ok) {
    showToast(data.message || 'Checking for updates...');
    showInlineBanner('update-confirm-banner', data.message || 'Checking for updates...', false);
    setTimeout(() => fetchStatus(false), 1200);
    setTimeout(() => fetchStatus(false), 3500);
  } else {
    showToast(data.error || 'Update check failed', true);
    showInlineBanner('update-confirm-banner', data.error || 'Update check failed', true);
  }
}

async function pushUpdateAllFrames() {
  return checkUpdateNow('all');
}

function uploadAndInstallApk() {
  const fileInput = document.getElementById('apk-file-input');
  const btn = document.getElementById('btn-upload-apk');
  if (!fileInput || !fileInput.files || fileInput.files.length === 0) {
    showToast(t('msg_select_apk'), true);
    showInlineBanner('update-confirm-banner', t('msg_select_apk'), true);
    return;
  }
  const file = fileInput.files[0];
  if (btn) {
    btn.disabled = true;
    setBtnLabel(btn, 'Uploading 0%...');
  }
  const xhr = new XMLHttpRequest();
  xhr.open('POST', `/api/update_upload?target=${encodeURIComponent(selectedTarget)}`, true);
  xhr.setRequestHeader('Content-Type', 'application/vnd.android.package-archive');
  xhr.upload.onprogress = function(ev) {
    if (ev.lengthComputable && btn) {
      const pct = Math.round((ev.loaded * 100) / ev.total);
      setBtnLabel(btn, `Uploading ${pct}%...`);
    }
  };
  xhr.onload = function() {
    if (btn) {
      btn.disabled = false;
      setBtnLabel(btn, t('btn_upload_apk'));
    }
    try {
      const data = JSON.parse(xhr.responseText || '{}');
      if (xhr.status >= 200 && xhr.status < 300 && data.ok) {
        showToast(data.message || 'APK uploaded & installing');
        showInlineBanner('update-confirm-banner', data.message || 'APK uploaded & installing', false);
        fileInput.value = '';
        setTimeout(() => fetchStatus(false), 1000);
      } else if (xhr.status === 403 && data.locked) {
        const lockedTarget = data.target || selectedTarget;
        fetchStatus(false, false);
        if (lockedTarget && lockedTarget !== 'self' && lockedTarget !== 'all') {
          openPeerAuthModal(lockedTarget, true);
        }
      } else {
        const err = data.error || ('Upload failed (HTTP ' + xhr.status + ')');
        showToast(err, true);
        showInlineBanner('update-confirm-banner', err, true);
      }
    } catch (e) {
      showToast('Invalid response from server', true);
    }
  };
  xhr.onerror = function() {
    if (btn) {
      btn.disabled = false;
      setBtnLabel(btn, t('btn_upload_apk'));
    }
    showToast('Network error during APK upload', true);
    showInlineBanner('update-confirm-banner', 'Network error during APK upload', true);
  };
  xhr.send(file);
}

if (typeof document.addEventListener === 'function') {
  document.addEventListener('visibilitychange', function() {
    if (document.visibilityState === 'visible') {
      fetchStatus(false, false);
    }
  });
}

applyTheme(currentTheme, false);
setLanguage(currentLang);
switchPortalTab(activeTab);
fetchStatus(true);
scheduleStatusPoll(5000);
</script>
</body>
</html>"""


_SELF_SIGNED_TLS_PEM = """-----BEGIN RSA PRIVATE KEY-----
MIIEpAIBAAKCAQEArNweH+Jh6YOYndjp70j5MsH/uLVYE9QvrD01m7XWAR5oZw5z
oU81klEnMZtRQet/oZGi7MuqjUk490HmhlGhYf6psKIUbFFV/jdXL0Y4MJNX43DZ
E9maD/nL7pKLKxjANTgVSEbevRfFCRBNPOWmRDDzLMljfp5ucWelqSQzsg+ra6Pr
IBfrlSwY8eAf/1qwTUpOAW4DEQYZx/Y2mwHgQqxBg1m765gcd2CYEtuL71fExhTu
rFOey/FzJAv3iVPpzs+NBl8y9YimgJUjzp8FQleSWWJcLA/CKaLpEXNT1Tey4Tbq
4U7g+E/1DsaIRbExLxqcMvL+PH1FnVR5tewzlQIDAQABAoIBAAiBQgguksOzAljN
2eC4le495k+XuJAtMfVHA7K4FSHz9Y4Qg3bt10RuMr/5lNtp81snN71v3eHatu9P
ckCsloSkS4QRzXBw5gq+fU8ppM0bCsl5fWzBGZfsofCIjElgC+Dyc/Wc6wuhtkOW
Zj53TCFxyR0sgXUy5Vs2DswOKG77yqGZxh1BDvk9HIDD7mCrpEN2V7oQOCaGYAaO
85VICQZmLCKbEbMOYH6sasN2vNIoY12n4E72SKsz3R6fe/s+b8kF7foBaFkuPPPg
LTpiHyLoI+dKyDvC8tvUvbOEqQbmIcc7AOHkcfbQ1cyP76oFpIq4Iuvn85QGGr8N
DzpYDRcCgYEA4jGj7RiCPqvmS5ZNrAy+o3t3mvrZ+8ZU99AQWT+C4NiifK31krTF
c5PKqQkViwprdoIhnM0+xWiDPCDgXKjkeEDk/oiB50sPCvI0gHjWelAOkVkrmUBx
EfOrY7aeVMvfWAKWs4l0UKBmcH6GmV/ZiOmltoQ1u3V9XJRvopC3dq8CgYEAw6NS
Obr1IF0PM20VUc0OOKLGVr1iCL26p95V4DJw4ZuQLVTMqBKnWOW8e89XOpS4a8u7
RZQWld3Pmn3nAHsEstFh7Dggq+HYHQklrl2ntmlPzpeZmkSkyr7KlRf0gub0qf6t
i4v9CAvKgY4CEZhzTPEMchWP7d6QipXevqkYCvsCgYBA+5nop73jW2dSF+BAqXir
ZvE5qQ+u8Y+/khrgSQrEpfgocaG3gA+p4K+8WEvEIj41UbVuYtjBxgDN6XQLqsnY
cmxXY8hONpYfwu2qawzTHuTQhRmtcYIKckKu5uwd2GRV2IiLE9ZCw5Iqh28L6SmJ
1/YvtVPqgxp82ngn8AOFKQKBgQCGK7IuqYuHYIsWR8+BRFJmgSvpPQTI3eXvTsoy
ciV8dIXSsP+SnQhsLVKwzqgSIwC/3P9YXpGGwpKob4RHjhbQ1EyGBpBRkRf4Adf3
13832M3E76+GX2FtMqAY1E76n45YL7OxqpYkOIHvjAbbLmSU9hQFAcit6B/VC6ex
tqIolQKBgQC4tRyxkEm+s7j9/4qpx4ctNyEi/16VvcrjYkYizuYsEh8PBHBxsl06
KJFx1NrdegjTfcjEI3XtCR7VcP61pHSh5RefU4KE4UZ+OeKJWPpO3Qzh0EI4nNYg
9OYJAkgm4WezskU91Q1Y70xsWUfnwr+g93YZHqzv4ZAgke6JaMOVYA==
-----END RSA PRIVATE KEY-----
-----BEGIN CERTIFICATE-----
MIIDTDCCAjSgAwIBAgIJAJ4F2erM+qmDMA0GCSqGSIb3DQEBCwUAMD0xCzAJBgNV
BAYTAlVTMRMwEQYDVQQKEwpQaG90b0ZyYW1lMRkwFwYDVQQDExBwaG90b2ZyYW1l
LmxvY2FsMB4XDTI2MTExMTAyMTAxOFoXDTM2MTEwODAyMTAxOFowPTELMAkGA1UE
BhMCVVMxEzARBgNVBAoTClBob3RvRnJhbWUxGTAXBgNVBAMTEHBob3RvZnJhbWUu
bG9jYWwwggEiMA0GCSqGSIb3DQEBAQUAA4IBDwAwggEKAoIBAQCs3B4f4mHpg5id
2OnvSPkywf+4tVgT1C+sPTWbtdYBHmhnDnOhTzWSUScxm1FB63+hkaLsy6qNSTj3
QeaGUaFh/qmwohRsUVX+N1cvRjgwk1fjcNkT2ZoP+cvukosrGMA1OBVIRt69F8UJ
EE085aZEMPMsyWN+nm5xZ6WpJDOyD6tro+sgF+uVLBjx4B//WrBNSk4BbgMRBhnH
9jabAeBCrEGDWbvrmBx3YJgS24vvV8TGFO6sU57L8XMkC/eJU+nOz40GXzL1iKaA
lSPOnwVCV5JZYlwsD8IpoukRc1PVN7LhNurhTuD4T/UOxohFsTEvGpwy8v48fUWd
VHm17DOVAgMBAAGjTzBNMB0GA1UdDgQWBBTfKpv/CIt5XxufvyDzJMaE9arXaTAs
BgNVHREEJTAjghBwaG90b2ZyYW1lLmxvY2Fsgglsb2NhbGhvc3SHBH8AAAEwDQYJ
KoZIhvcNAQELBQADggEBABJyV6FIOID7NhI72LyVmuxUtjGytOcob9GdY08DyBSK
irCgdZnV609d9Kv/pfP/Br6g1koeI9bG7CLHtPvjzi0xeGDsFyx1uKexTZXJeb+P
EVTn+i9AOWddQ1o5O5bNlEylO0jVBZ1r0JBqMkEbifqxHXNfdJhqgSf6nbGnmfni
5BK5QIV+BoOkJ/xI2dBZwbIPtqyv8gof4X4mhzsG7odqzbTUFckhbQpm/7FGLNn4
9gE6LOBvSw30+TEZnSHry/j5/cl5gRHq84Mfzam0HfR2KHO55uYCNP7LklGDKFfm
cZzxaR6uBnlMiLbqYlH9mXmdOHqonxDHzAua8xbbLr8=
-----END CERTIFICATE-----
"""


def create_portal_ssl_context() -> ssl.SSLContext:
    """
    Creates an `ssl.SSLContext` configured for the HTTPS Web Control Portal
    using the bundled self-signed TLS certificate & key in memory (via `/dev/shm`
    when available, unlinked immediately after loading into OpenSSL).
    """
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    shm_dir = "/dev/shm" if os.path.isdir("/dev/shm") and os.access("/dev/shm", os.W_OK) else None
    fd, tmp_pem = tempfile.mkstemp(prefix=".portal_tls_", suffix=".pem", dir=shm_dir)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(_SELF_SIGNED_TLS_PEM)
        ctx.load_cert_chain(certfile=tmp_pem)
    finally:
        try:
            os.unlink(tmp_pem)
        except Exception:
            pass
    return ctx


class _ThreadingHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        server_address: Any,
        RequestHandlerClass: Any,
        bind_and_activate: bool = True,
        ssl_context: Optional[ssl.SSLContext] = None,
    ):
        self.ssl_context = ssl_context
        super().__init__(server_address, RequestHandlerClass, bind_and_activate=bind_and_activate)

    def process_request_thread(self, request: Any, client_address: Any) -> None:
        if self.ssl_context is not None:
            try:
                request.settimeout(5.0)
                first_byte = request.recv(1, socket.MSG_PEEK)
                request.settimeout(None)
                if first_byte == b"\x16":
                    request = self.ssl_context.wrap_socket(request, server_side=True)
            except Exception:
                self.shutdown_request(request)
                return
        super().process_request_thread(request, client_address)


def create_portal_handler(
    app: "SlideshowApp",
    config_store: FrameConfigStore,
    login_fail_delay: float = 1.0,
    port: int = 8080,
) -> Type[http.server.BaseHTTPRequestHandler]:
    """
    Factory that returns a `BaseHTTPRequestHandler` class bound to `app` and `config_store`.
    Can be passed directly to `_ThreadingHTTPServer` in production or unit tests.
    """
    fleet_manager = FleetManager(
        app=app,
        config_store=config_store,
        port=port,
        edition="gphotos",
        platform="linux",
        enable_background_scan=(login_fail_delay >= 0.5),
    )

    class PortalHandler(http.server.BaseHTTPRequestHandler):
        fleet = fleet_manager

        def log_message(self, format: str, *args: Any):
            # Silence access logs completely so zero disk/RAM log spam occurs
            pass

        def _get_session_token(self) -> str:
            cookie_hdr = self.headers.get("Cookie", "")
            if not cookie_hdr:
                return ""
            c = http.cookies.SimpleCookie()
            try:
                c.load(cookie_hdr)
                if "frame_session" in c:
                    return c["frame_session"].value
            except Exception:
                pass
            return ""

        def _is_peer_cluster_request(self) -> bool:
            client_ip = self.client_address[0] if self.client_address else ""
            return verify_peer_request(self.headers, client_ip)

        def _is_peer_authed(self) -> bool:
            client_ip = self.client_address[0] if self.client_address else ""
            return verify_peer_password_auth(self.headers, client_ip, config_store)

        def _is_authenticated(self) -> bool:
            return config_store.verify_session_token(self._get_session_token()) or self._is_peer_authed()

        def _send_json(self, status_code: int, payload: Dict[str, Any], cookie_header: Optional[str] = None):
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            if cookie_header:
                self.send_header("Set-Cookie", cookie_header)
            self.end_headers()
            self.wfile.write(body)

        def _read_json_body(self) -> Dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0") or "0")
            if length <= 0 or length > 65536:
                return {}
            raw = self.rfile.read(length)
            try:
                return json.loads(raw.decode("utf-8"))
            except Exception:
                return {}

        def _sync_bound_port(self):
            try:
                srv_port = int(self.server.server_address[1])
                if srv_port > 0:
                    fleet_manager.port = srv_port
            except Exception:
                pass

        def _is_admin_restricted_for_client(self) -> bool:
            if not bool(getattr(app.args, "vpn_only_admin", False)):
                return False
            client_ip = self.client_address[0] if self.client_address else ""
            local_ip = ""
            try:
                sock_addr = self.connection.getsockname()
                if sock_addr and len(sock_addr) >= 1:
                    local_ip = str(sock_addr[0])
            except Exception:
                pass
            return not (is_vpn_or_localhost_ip(client_ip) or is_vpn_or_localhost_ip(local_ip))

        def do_GET(self):
            self._sync_bound_port()
            if hasattr(app, "web_frame") and app.web_frame is not None:
                if app.web_frame.handle_http_get(self, is_dedicated_port=False):
                    return
            parsed = urllib.parse.urlparse(self.path)
            if self._is_admin_restricted_for_client():
                if parsed.path in ("/", "/index.html"):
                    self.send_response(302)
                    self.send_header("Location", "/frame")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                self._send_json(403, {
                    "ok": False,
                    "error": "Admin Portal access is restricted to VPN / localhost connections.",
                })
                return
            if parsed.path in ("/", "/index.html"):
                body = WEB_PORTAL_HTML.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
                return

            if parsed.path.startswith("/assets/m3/"):
                asset_name = parsed.path[len("/assets/m3/"):]
                accept_enc = (self.headers.get("Accept-Encoding", "") or "").lower()
                asset = get_m3_asset(asset_name, accept_gzip=("gzip" in accept_enc))
                if asset is not None:
                    body, is_gz = asset
                    self.send_response(200)
                    self.send_header("Content-Type", "application/javascript; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    if is_gz:
                        self.send_header("Content-Encoding", "gzip")
                    self.send_header("Cache-Control", "public, max-age=604800, immutable")
                    self.end_headers()
                    self.wfile.write(body)
                    return
                self._send_json(404, {"error": "Not found"})
                return

            if parsed.path == "/api/fleet/ping":
                if self._is_peer_cluster_request():
                    self._send_json(200, fleet_manager.build_ping_payload(peer_authorized=self._is_peer_authed()))
                else:
                    self._send_json(200, fleet_manager.build_ping_payload())
                return

            if parsed.path == "/api/status":
                authed = self._is_authenticated()
                cur_settings = app.get_current_settings_dict()
                if not authed:
                    if self._is_peer_cluster_request():
                        self._send_json(403, {
                            "ok": False,
                            "authenticated": False,
                            "locked": True,
                            "error": "Password required for this frame",
                        })
                    else:
                        self._send_json(200, {
                            "authenticated": False,
                            "is_default_password": config_store.is_default_password(),
                            "language": cur_settings.get("language", "en"),
                        })
                    return

                qs = urllib.parse.parse_qs(parsed.query)
                target = (qs.get("target", [""])[0] or "").strip()
                trigger_scan = (qs.get("scan", ["0"])[0] == "1")

                # Avoid recursive fleet scan when another peer is querying our /api/status
                is_peer_call = self._is_peer_authed()

                target_locked = False
                locked_target = ""
                remote: Optional[Dict[str, Any]] = None
                if target and not fleet_manager.is_self_target(target) and target != "all":
                    remote = fleet_manager.get_target_status(target)
                fleet_nodes = [] if is_peer_call else fleet_manager.get_fleet_nodes(trigger_scan=trigger_scan)

                if remote is not None:
                    if remote.get("ok"):
                        self._send_json(200, {
                            "authenticated": True,
                            "is_default_password": config_store.is_default_password(),
                            "language": cur_settings.get("language", "en"),
                            "target": remote.get("target", target),
                            "target_edition": remote.get("edition", "gphotos"),
                            "target_platform": remote.get("platform", "linux"),
                            "status": remote["status"],
                            "settings": remote["settings"],
                            "log_tail": remote.get("log_tail", ""),
                            "fleet": fleet_nodes,
                        })
                        return
                    if remote.get("locked"):
                        target_locked = True
                        locked_target = remote.get("target") or target
                    elif remote.get("unreachable"):
                        self._send_json(200, {
                            "authenticated": True,
                            "is_default_password": config_store.is_default_password(),
                            "language": cur_settings.get("language", "en"),
                            "target": remote.get("target", target),
                            "target_unreachable": True,
                            "target_error": remote.get("error", f"Peer {target} is temporarily unreachable"),
                            "fleet": fleet_nodes,
                        })
                        return

                st = app.get_status_snapshot()
                fallback_payload = {
                    "authenticated": True,
                    "is_default_password": config_store.is_default_password(),
                    "language": cur_settings.get("language", "en"),
                    "target": "self",
                    "target_edition": st.get("edition", "gphotos"),
                    "target_platform": st.get("platform", "linux"),
                    "status": st,
                    "settings": cur_settings,
                    "log_tail": app.get_ram_log_tail(35),
                    "fleet": fleet_nodes,
                }
                if target_locked:
                    fallback_payload["target_locked"] = True
                    fallback_payload["locked_target"] = locked_target
                self._send_json(200, fallback_payload)
                return

            self._send_json(404, {"error": "Not found"})

        def do_POST(self):
            self._sync_bound_port()
            if self._is_admin_restricted_for_client():
                self._send_json(403, {
                    "ok": False,
                    "error": "Admin Portal access is restricted to VPN / localhost connections.",
                })
                return
            parsed = urllib.parse.urlparse(self.path)

            if parsed.path == "/api/update_upload":
                if not self._is_authenticated():
                    if self._is_peer_cluster_request():
                        self._send_json(403, {"ok": False, "locked": True, "error": "Password required for this frame"})
                    else:
                        self._send_json(401, {"ok": False, "error": "Authentication required"})
                    return
                qs = urllib.parse.parse_qs(parsed.query)
                target = (qs.get("target", ["self"])[0] or "self").strip()
                length = int(self.headers.get("Content-Length", "0") or "0")
                if length <= 10240 or length > 160 * 1024 * 1024:
                    self._send_json(400, {"ok": False, "error": f"Invalid APK size ({length} bytes)"})
                    return
                apk_bytes = self.rfile.read(length)
                code, resp = fleet_manager.proxy_apk_upload(target, apk_bytes)
                self._send_json(code, resp)
                return

            data = self._read_json_body()

            if parsed.path == "/api/login":
                pw = str(data.get("password", ""))
                if config_store.verify_password(pw):
                    token = config_store.create_session_token()
                    cookie = f"frame_session={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age=2592000"
                    self._send_json(200, {"ok": True}, cookie_header=cookie)
                else:
                    if login_fail_delay > 0:
                        time.sleep(login_fail_delay)
                    self._send_json(401, {"ok": False, "error": "Invalid password"})
                return

            if parsed.path == "/api/logout":
                cookie = "frame_session=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0"
                self._send_json(200, {"ok": True}, cookie_header=cookie)
                return

            if parsed.path == "/api/fleet/verify_peer":
                if not self._is_peer_cluster_request():
                    self._send_json(403, {"ok": False, "error": "Peer cluster trust required"})
                    return
                pw = str(data.get("password", ""))
                if config_store.verify_password(pw):
                    self._send_json(200, {"ok": True, "peer_pw_token": config_store.get_peer_pw_token()})
                else:
                    if login_fail_delay > 0:
                        time.sleep(login_fail_delay)
                    self._send_json(401, {"ok": False, "error": "Invalid password"})
                return

            if not self._is_authenticated():
                if self._is_peer_cluster_request():
                    self._send_json(403, {"ok": False, "locked": True, "error": "Password required for this frame"})
                else:
                    self._send_json(401, {"ok": False, "error": "Authentication required"})
                return

            if parsed.path == "/api/fleet/add_peer":
                host = str(data.get("host", "")).strip()
                ok, msg, node = fleet_manager.add_manual_peer(host)
                if ok:
                    self._send_json(200, {
                        "ok": True,
                        "message": msg,
                        "node": node,
                        "requires_password": bool(node and node.get("locked", False)),
                        "fleet": fleet_manager.get_fleet_nodes(),
                    })
                else:
                    self._send_json(400, {"ok": False, "error": msg})
                return

            if parsed.path == "/api/fleet/unlock_peer":
                target = str(data.get("target", "")).strip()
                pw = str(data.get("password", ""))
                code, resp = fleet_manager.unlock_peer(target, pw)
                self._send_json(code, resp)
                return

            if parsed.path == "/api/fleet/remove_peer":
                target = str(data.get("target", "")).strip()
                fleet_manager.remove_peer(target)
                self._send_json(200, {"ok": True, "fleet": fleet_manager.get_fleet_nodes()})
                return

            if parsed.path == "/api/fleet/sync_password":
                new_pw = str(data.get("new_password", ""))
                if len(new_pw) < 4:
                    self._send_json(400, {"ok": False, "error": "New password must be at least 4 characters"})
                    return
                config_store.change_password(new_pw)
                logger.info("🔐 Web portal password synced from LAN peer.")
                self._send_json(200, {"ok": True})
                return

            if parsed.path == "/api/password":
                target = str(data.get("target", "self")).strip()
                cur_pw = str(data.get("current_password", ""))
                new_pw = str(data.get("new_password", ""))
                code, resp, cookie = fleet_manager.execute_password(target, cur_pw, new_pw)
                self._send_json(code, resp, cookie_header=cookie)
                return

            if parsed.path == "/api/settings":
                target = str(data.get("target", "self")).strip()
                try:
                    code, resp = fleet_manager.execute_settings(target, data)
                except Exception as e:
                    # Never drop the connection: the browser would only show a generic "Network error".
                    logger.exception("Web Portal /api/settings failed")
                    code, resp = 500, {"ok": False, "error": f"Internal error while saving settings: {type(e).__name__}: {e}"}
                self._send_json(code, resp)
                return

            if parsed.path == "/api/action":
                target = str(data.get("target", "self")).strip()
                action = str(data.get("action", ""))
                album_arg = str(data.get("album", "")).strip()
                pwd_arg = str(data.get("pwd", "")).strip()
                try:
                    code, resp = fleet_manager.execute_action(target, action, album_arg=album_arg, pwd_arg=pwd_arg)
                except Exception as e:
                    logger.exception("Web Portal /api/action failed")
                    code, resp = 500, {"ok": False, "error": f"Internal error while running action: {type(e).__name__}: {e}"}
                self._send_json(code, resp)
                return

            self._send_json(404, {"error": "Unknown endpoint"})

    return PortalHandler


def start_web_config_server(app: "SlideshowApp", config_store: FrameConfigStore, port: int = 8080):
    if port <= 0:
        return

    initial_host = getattr(app.args, "device_name", "") or MDNS_HOSTNAME
    start_mdns_responder(app._get_local_ip, hostname=initial_host)

    def _server_worker():
        ssl_ctx = create_portal_ssl_context()
        candidates = [port] + [p for p in (8080, 8081, 8082, 8088) if p != port]
        for cand_port in candidates:
            try:
                handler_cls = create_portal_handler(app, config_store, port=cand_port)
                srv = _ThreadingHTTPServer(("0.0.0.0", cand_port), handler_cls, ssl_context=ssl_ctx)
                try:
                    app.args.web_port = cand_port
                    app._cached_demo_pill = None
                    app.full_redraw_needed = True
                except Exception:
                    pass
                logger.info(
                    "🌐 Password-protected Web Control Portal listening on http://%s:%d (http://0.0.0.0:%d)",
                    get_active_mdns_hostname(),
                    cand_port,
                    cand_port,
                )
                srv.serve_forever()
                return
            except Exception as e:
                logger.warning("Could not bind Web Control Portal on port %d (%s); trying next candidate port...", cand_port, e)
        logger.error("Failed to start Web Control Portal on any candidate port %s", candidates)

    threading.Thread(target=_server_worker, name="WebConfigServerThread", daemon=True).start()
