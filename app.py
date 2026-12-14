"""
Stream Ghar — Accounts & Agency Live Tracking Dashboard
Tagline: YOUR VOICE, YOUR HOME
Structured for Streamlit Community Cloud deployment.
"""

from __future__ import annotations

import base64
import json
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
import re

import pandas as pd
import streamlit as st

# ---------------------------------------------------------------------------
# Paths & Constants
# ---------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent
LOGO_PATH = BASE_DIR / "logo.png"
LEDGER_FILE = BASE_DIR / "ledger_history.csv"
AUTH_CONFIG_FILE = BASE_DIR / "auth_config.json"

DEFAULT_LOGIN_ID = "admin"
DEFAULT_PASSWORD = "streamghar2026"
DEFAULT_BASE_COIN_RATE = 9.10
DEFAULT_EXCHANGE_RATE = 95.0

IST_TZ = timezone(timedelta(hours=5, minutes=30))

LEDGER_COLUMNS = [
    "ID No.",
    "Agency Name",
    "Agency ID No.",
    "Date & Time",
    "Loaded (Coins)",
    "Exact USD ($)",
    "Rounded USD ($)",
    "Commission / Amount to be Paid (₹)",
    "Old Balance (₹)",
    "Paid Amount (₹)",
    "Remaining Balance (₹)",
]


# ---------------------------------------------------------------------------
# Time, Formatting & Calculation Engine
# ---------------------------------------------------------------------------
def now_ist() -> datetime:
    """Return the current timezone-aware datetime in IST (UTC+05:30)."""
    return datetime.now(IST_TZ)


def format_inr(amount: float) -> str:
    """Format a numeric INR value with ₹ symbol and clean decimal handling."""
    value = float(amount)
    sign = "-" if value < 0 else ""
    abs_val = abs(value)
    if abs(abs_val - round(abs_val)) < 1e-6:
        return f"{sign}₹{int(round(abs_val)):,}"
    return f"{sign}₹{abs_val:,.2f}"


def format_coins_millions(coins_m: float) -> str:
    """Format coin quantity in Millions with trailing 'M' (e.g., 1M, 1.5M, 10M)."""
    rounded = round(float(coins_m), 4)
    if abs(rounded - round(rounded)) < 1e-6:
        return f"{int(round(rounded))}M"
    return f"{rounded:g}M"


def parse_coins_millions(raw_value: object) -> float:
    """Parse a 'Loaded (Coins)' value like '10M' or '1.50M' into a float."""
    if raw_value is None or (isinstance(raw_value, float) and pd.isna(raw_value)):
        return 0.0
    text = str(raw_value).strip().upper().rstrip("M").replace(",", "")
    try:
        return float(text)
    except ValueError:
        return 0.0


def calculate_entry_metrics(
    coins_loaded: float,
    base_coin_rate: float,
    exchange_rate: float,
    old_balance: float,
    paid_amount: float,
) -> dict[str, float | int]:
    """
    Execute the exact Stream Ghar calculation rules:
      - Exact USD Value = coins_loaded * base_coin_rate
      - Rounded USD Value ($) = round(exact_usd)
      - Commission / Amount to be Paid (INR) = rounded_usd * exchange_rate
      - Total Payable (INR) = amount_to_be_paid + old_balance
      - Remaining Balance (INR) = total_payable - paid_amount
    """
    coins = max(0.0, float(coins_loaded))
    rate_usd = max(0.0, float(base_coin_rate))
    fx_inr = max(0.0, float(exchange_rate))
    old_bal = float(old_balance)
    paid = max(0.0, float(paid_amount))

    exact_usd = coins * rate_usd
    rounded_usd = int(round(exact_usd))
    amount_to_be_paid = round(rounded_usd * fx_inr, 2)
    total_payable = round(amount_to_be_paid + old_bal, 2)
    remaining_balance = round(total_payable - paid, 2)

    return {
        "exact_usd": round(exact_usd, 2),
        "rounded_usd": rounded_usd,
        "amount_to_be_paid": amount_to_be_paid,
        "total_payable": total_payable,
        "remaining_balance": remaining_balance,
    }


def compute_kpis(df: pd.DataFrame) -> dict[str, float]:
    """
    Compute the 4 top KPI metrics from the ledger DataFrame.
    Uses carryover-aware agency pending calculation so carried-over Old Balance
    is neither double-counted nor omitted when an opening balance exists.
    """
    if df.empty:
        return {
            "total_coins_m": 0.0,
            "total_amount_to_pay": 0.0,
            "total_paid": 0.0,
            "total_pending": 0.0,
        }

    total_coins_m = sum(parse_coins_millions(v) for v in df["Loaded (Coins)"])
    total_amount_to_pay = float(
        pd.to_numeric(df["Commission / Amount to be Paid (₹)"], errors="coerce")
        .fillna(0.0)
        .sum()
    )
    total_paid = float(
        pd.to_numeric(df["Paid Amount (₹)"], errors="coerce").fillna(0.0).sum()
    )

    agency_pending_map: dict[str, float] = {}
    for _, row in df.iterrows():
        agency_id = str(row.get("Agency ID No.", "")).strip().upper()
        agency_name = str(row.get("Agency Name", "")).strip().lower()
        key = agency_id or agency_name or "__unknown__"

        amt_to_pay = float(
            pd.to_numeric(row.get("Commission / Amount to be Paid (₹)", 0.0), errors="coerce")
            or 0.0
        )
        old_bal = float(
            pd.to_numeric(row.get("Old Balance (₹)", 0.0), errors="coerce") or 0.0
        )
        paid = float(
            pd.to_numeric(row.get("Paid Amount (₹)", 0.0), errors="coerce") or 0.0
        )

        prev_pending = agency_pending_map.get(key, 0.0)
        carried = min(old_bal, max(0.0, prev_pending)) if old_bal > 0 else 0.0
        extra_old = old_bal - carried
        agency_pending_map[key] = round(prev_pending + amt_to_pay + extra_old - paid, 2)

    total_pending = round(sum(agency_pending_map.values()), 2)

    return {
        "total_coins_m": round(total_coins_m, 4),
        "total_amount_to_pay": round(total_amount_to_pay, 2),
        "total_paid": round(total_paid, 2),
        "total_pending": total_pending,
    }


# ---------------------------------------------------------------------------
# Persistence & Auth Helpers
# ---------------------------------------------------------------------------
def _read_cloud_auth_secrets() -> dict[str, str] | None:
    """Safely read [auth] credentials from st.secrets if configured."""
    try:
        if "auth" in st.secrets:
            auth_sec = st.secrets["auth"]
            login_id = str(
                auth_sec.get("login_id") or auth_sec.get("username") or ""
            ).strip()
            password = str(auth_sec.get("password") or "")
            if login_id and password:
                return {"login_id": login_id, "password": password}
    except Exception:
        return None
    return None


def load_auth_credentials() -> dict[str, str]:
    """
    Resolve active admin credentials:
      1. Custom credentials updated in-app (auth_config.json with custom=True)
      2. Streamlit Cloud st.secrets["auth"]
      3. Local auth_config.json fallback (seeded with admin / streamghar2026)
    """
    if AUTH_CONFIG_FILE.exists():
        try:
            data = json.loads(AUTH_CONFIG_FILE.read_text(encoding="utf-8"))
            if data.get("custom") and data.get("login_id") and data.get("password"):
                return {
                    "login_id": str(data["login_id"]),
                    "password": str(data["password"]),
                }
        except Exception:
            pass

    cloud_auth = _read_cloud_auth_secrets()
    if cloud_auth:
        return cloud_auth

    if AUTH_CONFIG_FILE.exists():
        try:
            data = json.loads(AUTH_CONFIG_FILE.read_text(encoding="utf-8"))
            if data.get("login_id") and data.get("password"):
                return {
                    "login_id": str(data["login_id"]),
                    "password": str(data["password"]),
                }
        except Exception:
            pass

    default_payload = {
        "login_id": DEFAULT_LOGIN_ID,
        "password": DEFAULT_PASSWORD,
        "custom": False,
    }
    try:
        AUTH_CONFIG_FILE.write_text(
            json.dumps(default_payload, indent=2), encoding="utf-8"
        )
    except OSError:
        pass
    return {"login_id": DEFAULT_LOGIN_ID, "password": DEFAULT_PASSWORD}


def save_auth_credentials(login_id: str, password: str) -> None:
    """Persist updated admin credentials to auth_config.json."""
    payload = {
        "login_id": login_id.strip(),
        "password": password,
        "custom": True,
    }
    AUTH_CONFIG_FILE.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def load_ledger() -> pd.DataFrame:
    """Load persistent ledger_history.csv with strict column schema and numeric coercion."""
    if not LEDGER_FILE.exists():
        empty_df = pd.DataFrame(columns=LEDGER_COLUMNS)
        save_ledger(empty_df)
        return empty_df

    try:
        df = pd.read_csv(LEDGER_FILE, dtype=str).fillna("")
    except Exception:
        return pd.DataFrame(columns=LEDGER_COLUMNS)

    for col in LEDGER_COLUMNS:
        if col not in df.columns:
            df[col] = ""

    df = df[LEDGER_COLUMNS].copy()
    numeric_cols = [
        "Exact USD ($)",
        "Rounded USD ($)",
        "Commission / Amount to be Paid (₹)",
        "Old Balance (₹)",
        "Paid Amount (₹)",
        "Remaining Balance (₹)",
    ]
    for col in numeric_cols:
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0.0)
    df["Rounded USD ($)"] = df["Rounded USD ($)"].round(0).astype(int)
    return df


def save_ledger(df: pd.DataFrame) -> None:
    """Persist the full ledger DataFrame to ledger_history.csv."""
    out_df = df.reindex(columns=LEDGER_COLUMNS).copy()
    out_df.to_csv(LEDGER_FILE, index=False, encoding="utf-8-sig")


def next_entry_id(df: pd.DataFrame) -> str:
    """Suggest the next sequential Entry ID (e.g., SG-001, SG-002)."""
    if df.empty:
        return "SG-001"
    max_num = 0
    for val in df["ID No."].astype(str):
        match = re.search(r"(\d+)$", val.strip())
        if match:
            max_num = max(max_num, int(match.group(1)))
    return f"SG-{max_num + 1:03d}"


def get_agency_directory(df: pd.DataFrame) -> dict[str, dict[str, object]]:
    """Return latest known Agency ID No. and Remaining Balance per agency."""
    directory: dict[str, dict[str, object]] = {}
    if df.empty:
        return directory

    for _, row in df.iterrows():
        name = str(row["Agency Name"]).strip()
        aid = str(row["Agency ID No."]).strip()
        if not name:
            continue
        label = f"{name} ({aid})" if aid else name
        directory[label] = {
            "agency_name": name,
            "agency_id": aid,
            "latest_remaining": float(row["Remaining Balance (₹)"]),
        }
    return directory


def build_excel_bytes(df: pd.DataFrame) -> bytes:
    """Export the ledger and KPI summary to a styled Excel (.xlsx) workbook."""
    output = BytesIO()
    export_df = df.reindex(columns=LEDGER_COLUMNS).copy()
    kpis = compute_kpis(export_df)

    summary_df = pd.DataFrame(
        [
            {"Metric": "Total Coins Loaded", "Value": format_coins_millions(kpis["total_coins_m"])},
            {"Metric": "Total Amount to be Paid (INR)", "Value": kpis["total_amount_to_pay"]},
            {"Metric": "Total Paid Amount (INR)", "Value": kpis["total_paid"]},
            {"Metric": "Total Pending Balance (INR)", "Value": kpis["total_pending"]},
            {"Metric": "Exported At (IST)", "Value": now_ist().strftime("%Y-%m-%d %H:%M:%S IST")},
        ]
    )

    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        export_df.to_excel(writer, index=False, sheet_name="Ledger History")
        summary_df.to_excel(writer, index=False, sheet_name="KPI Summary")

        from openpyxl.styles import Alignment, Font, PatternFill

        header_fill = PatternFill(start_color="F37021", end_color="F37021", fill_type="solid")
        header_font = Font(bold=True, color="FFFFFF")

        for sheet_name in ("Ledger History", "KPI Summary"):
            ws = writer.sheets[sheet_name]
            for cell in ws[1]:
                cell.fill = header_fill
                cell.font = header_font
                cell.alignment = Alignment(horizontal="center", vertical="center")
            for column_cells in ws.columns:
                max_len = max(
                    len(str(c.value)) if c.value is not None else 0 for c in column_cells
                )
                ws.column_dimensions[column_cells[0].column_letter].width = min(
                    max(max_len + 4, 14), 38
                )

    return output.getvalue()


# ---------------------------------------------------------------------------
# Brand Assets & Styling
# ---------------------------------------------------------------------------
@st.cache_data(show_spinner=False)
def get_logo_base64() -> str:
    """Return base64-encoded PNG data for logo.png."""
    if not LOGO_PATH.exists():
        return ""
    return base64.b64encode(LOGO_PATH.read_bytes()).decode("ascii")


def render_brand_lockup(
    centered: bool = True,
    width_px: int = 210,
    compact: bool = False,
    subtitle: str = "",
) -> None:
    """
    Render the Stream Ghar emblem & wordmark from logo.png along with crisp
    'YOUR VOICE, YOUR HOME' typography underneath in a single HTML block.
    """
    b64 = get_logo_base64()
    align = "center" if centered else "left"
    margin = "0 auto" if centered else "0"
    tagline_size = "0.74rem" if compact else "0.82rem"
    letter_spacing = "0.18em" if compact else "0.20em"

    if b64:
        img_html = (
            f'<div style="display:inline-block;background:#0A0A0A;padding:8px 14px;'
            f'border-radius:12px;">'
            f'<img src="data:image/png;base64,{b64}" alt="Stream Ghar Logo" '
            f'style="width:{width_px}px;max-width:100%;height:auto;display:block;margin:{margin};" />'
            f"</div>"
        )
    else:
        img_html = (
            '<div style="font-size:2rem;font-weight:800;letter-spacing:0.02em;">'
            '<span style="color:#FFFFFF;">Stream </span>'
            '<span style="color:#F37021;">Ghar</span></div>'
        )

    tagline_html = (
        f'<div style="margin-top:8px;font-size:{tagline_size};font-weight:700;'
        f'letter-spacing:{letter_spacing};text-transform:uppercase;color:#F37021;'
        f'white-space:nowrap;">'
        f'<span style="color:#525252;">&mdash;&mdash;</span> '
        f'<span style="color:#FFFFFF;">YOUR</span> '
        f'<span style="color:#F37021;">VOICE</span>'
        f'<span style="color:#FFFFFF;">, YOUR</span> '
        f'<span style="color:#F37021;">HOME</span> '
        f'<span style="color:#525252;">&mdash;&mdash;</span>'
        f"</div>"
    )

    subtitle_html = (
        f'<div class="sg-login-subtitle">{subtitle}</div>' if subtitle else ""
    )

    st.markdown(
        f'<div style="text-align:{align};">{img_html}{tagline_html}{subtitle_html}</div>',
        unsafe_allow_html=True,
    )


def inject_global_css(authenticated: bool) -> None:
    """Inject custom Stream Ghar matte-black & tiger-orange CSS."""
    login_form_css = (
        """
        [data-testid="stSidebar"], [data-testid="collapsedControl"] {
            display: none !important;
        }
        [data-testid="stForm"] {
            background: linear-gradient(180deg, #161616 0%, #121212 100%) !important;
            border: 1px solid rgba(243, 112, 33, 0.45) !important;
            border-radius: 14px !important;
            padding: 1.5rem !important;
            box-shadow: 0 18px 48px rgba(0, 0, 0, 0.72), 0 0 28px rgba(243, 112, 33, 0.10) !important;
        }
        """
        if not authenticated
        else ""
    )

    st.markdown(
        f"""
        <style>
        {login_form_css}

        /* Base Dark Canvas */
        .stApp {{
            background-color: #0A0A0A;
            color: #FFFFFF;
        }}
        .block-container {{
            padding-top: 1.4rem;
            padding-bottom: 2.5rem;
            max-width: 1380px;
        }}

        /* Sidebar */
        [data-testid="stSidebar"] {{
            background-color: #0F0F0F;
            border-right: 1px solid #262626;
        }}

        /* Inputs & Selectboxes */
        div[data-baseweb="input"] > div,
        div[data-baseweb="select"] > div,
        .stNumberInput input,
        .stTextInput input,
        .stDateInput input,
        .stTimeInput input {{
            background-color: #141414 !important;
            color: #FFFFFF !important;
            border-color: #262626 !important;
            border-radius: 8px !important;
        }}
        div[data-baseweb="input"] > div:focus-within,
        div[data-baseweb="select"] > div:focus-within {{
            border-color: #F37021 !important;
            box-shadow: 0 0 0 1px rgba(243, 112, 33, 0.35) !important;
        }}

        /* Buttons */
        button[kind="primary"],
        .stFormSubmitButton button {{
            background-color: #F37021 !important;
            color: #FFFFFF !important;
            border: 1px solid #F37021 !important;
            font-weight: 700 !important;
            border-radius: 8px !important;
            transition: all 0.18s ease-in-out;
        }}
        button[kind="primary"]:hover,
        .stFormSubmitButton button:hover {{
            background-color: #FF8236 !important;
            border-color: #FF8236 !important;
            box-shadow: 0 4px 16px rgba(243, 112, 33, 0.32);
        }}
        button[kind="secondary"],
        .stDownloadButton button {{
            background-color: #141414 !important;
            color: #FFFFFF !important;
            border: 1px solid #262626 !important;
            border-radius: 8px !important;
            font-weight: 600 !important;
        }}
        button[kind="secondary"]:hover,
        .stDownloadButton button:hover {{
            border-color: #F37021 !important;
            color: #F37021 !important;
        }}

        /* Expanders & Containers */
        [data-testid="stExpander"] {{
            background-color: #141414;
            border: 1px solid #262626;
            border-radius: 10px;
        }}

        /* Login Card Subtitle */
        .sg-login-subtitle {{
            color: #A3A3A3;
            font-size: 0.85rem;
            margin-top: 0.6rem;
            margin-bottom: 0.9rem;
            letter-spacing: 0.03em;
            text-align: center;
        }}

        /* Dashboard Header Banner */
        .sg-header-card {{
            background: linear-gradient(90deg, #141414 0%, #18120E 100%);
            border: 1px solid #262626;
            border-left: 4px solid #F37021;
            border-radius: 12px;
            padding: 0.9rem 1.25rem;
            margin-bottom: 1.15rem;
        }}

        /* KPI Cards */
        .sg-kpi-card {{
            background-color: #141414;
            border: 1px solid #262626;
            border-top: 3px solid #F37021;
            border-radius: 12px;
            padding: 1rem 1.15rem;
            height: 100%;
        }}
        .sg-kpi-label {{
            color: #A3A3A3;
            font-size: 0.78rem;
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 0.06em;
            margin-bottom: 0.35rem;
        }}
        .sg-kpi-value {{
            color: #FFFFFF;
            font-size: 1.7rem;
            font-weight: 800;
            line-height: 1.2;
        }}
        .sg-kpi-sub {{
            color: #737373;
            font-size: 0.75rem;
            margin-top: 0.28rem;
        }}

        /* Section Card Title */
        .sg-section-title {{
            font-size: 1.08rem;
            font-weight: 700;
            color: #FFFFFF;
            border-left: 3px solid #F37021;
            padding-left: 0.65rem;
            margin: 1.15rem 0 0.75rem 0;
        }}

        /* Live Preview Banner */
        .sg-preview-banner {{
            background: linear-gradient(135deg, #17120E 0%, #141414 100%);
            border: 1.5px solid #F37021;
            border-radius: 12px;
            padding: 0.95rem 1.15rem;
            margin: 0.75rem 0 0.85rem 0;
            box-shadow: 0 0 22px rgba(243, 112, 33, 0.12);
        }}
        .sg-preview-header {{
            color: #F37021;
            font-size: 0.76rem;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.1em;
            margin-bottom: 0.55rem;
        }}
        .sg-preview-grid {{
            display: grid;
            grid-template-columns: repeat(5, minmax(0, 1fr));
            gap: 0.75rem;
        }}
        @media (max-width: 900px) {{
            .sg-preview-grid {{
                grid-template-columns: repeat(2, minmax(0, 1fr));
            }}
        }}
        .sg-preview-item {{
            background-color: #0D0D0D;
            border: 1px solid #262626;
            border-radius: 8px;
            padding: 0.55rem 0.75rem;
        }}
        .sg-preview-k {{
            color: #A3A3A3;
            font-size: 0.72rem;
            margin-bottom: 0.2rem;
        }}
        .sg-preview-v {{
            color: #FFFFFF;
            font-size: 1.08rem;
            font-weight: 700;
        }}
        </style>
        """,
        unsafe_allow_html=True,
    )


# ---------------------------------------------------------------------------
# Session State Initialization
# ---------------------------------------------------------------------------
def init_session_state() -> None:
    """Initialize persistent session keys across reruns."""
    if "authenticated" not in st.session_state:
        st.session_state.authenticated = False
    if "admin_user" not in st.session_state:
        st.session_state.admin_user = ""
    if "ledger_df" not in st.session_state:
        st.session_state.ledger_df = load_ledger()
    if "base_coin_rate" not in st.session_state:
        st.session_state.base_coin_rate = DEFAULT_BASE_COIN_RATE
    if "exchange_rate" not in st.session_state:
        st.session_state.exchange_rate = DEFAULT_EXCHANGE_RATE

    df = st.session_state.ledger_df
    if st.session_state.pop("_reset_entry_form", False):
        current_ist = now_ist()
        st.session_state.entry_id_input = next_entry_id(df)
        st.session_state.quick_agency_select = "— New / Manual Agency —"
        st.session_state.agency_name_input = ""
        st.session_state.agency_id_input = ""
        st.session_state.coins_loaded_input = 1.0
        st.session_state.old_balance_input = 0.0
        st.session_state.paid_amount_input = 0.0
        st.session_state.entry_date_input = current_ist.date()
        st.session_state.entry_time_input = current_ist.time().replace(
            second=0, microsecond=0
        )
    elif st.session_state.pop("_sync_entry_id", False):
        st.session_state.entry_id_input = next_entry_id(df)

    if "entry_id_input" not in st.session_state:
        st.session_state.entry_id_input = next_entry_id(df)
    if "agency_name_input" not in st.session_state:
        st.session_state.agency_name_input = ""
    if "agency_id_input" not in st.session_state:
        st.session_state.agency_id_input = ""
    if "old_balance_input" not in st.session_state:
        st.session_state.old_balance_input = 0.0
    if "coins_loaded_input" not in st.session_state:
        st.session_state.coins_loaded_input = 1.0
    if "paid_amount_input" not in st.session_state:
        st.session_state.paid_amount_input = 0.0
    if "entry_date_input" not in st.session_state:
        st.session_state.entry_date_input = now_ist().date()
    if "entry_time_input" not in st.session_state:
        st.session_state.entry_time_input = now_ist().time().replace(second=0, microsecond=0)
    if "quick_agency_select" not in st.session_state:
        st.session_state.quick_agency_select = "— New / Manual Agency —"


def on_quick_agency_change() -> None:
    """Auto-fill Agency Name, Agency ID No., and latest Old Balance from history."""
    selected = st.session_state.get("quick_agency_select", "— New / Manual Agency —")
    if selected == "— New / Manual Agency —":
        st.session_state.agency_name_input = ""
        st.session_state.agency_id_input = ""
        st.session_state.old_balance_input = 0.0
        return

    directory = get_agency_directory(st.session_state.ledger_df)
    info = directory.get(selected)
    if info:
        st.session_state.agency_name_input = str(info["agency_name"])
        st.session_state.agency_id_input = str(info["agency_id"])
        st.session_state.old_balance_input = max(0.0, float(info["latest_remaining"]))


# ---------------------------------------------------------------------------
# UI Screens
# ---------------------------------------------------------------------------
def render_login_screen() -> None:
    """Render the centered Stream Ghar admin authentication gate."""
    st.markdown("<div style='height: 3vh;'></div>", unsafe_allow_html=True)
    _, center_col, _ = st.columns([1, 1.35, 1])

    with center_col:
        render_brand_lockup(
            centered=True,
            width_px=210,
            subtitle="Accounts &amp; Agency Live Tracking Dashboard",
        )

        with st.form("admin_login_form", clear_on_submit=False):
            login_id = st.text_input(
                "Login ID",
                placeholder="Enter admin login ID",
                key="login_id_field",
            )
            password = st.text_input(
                "Password",
                type="password",
                placeholder="Enter password",
                key="login_password_field",
            )
            submitted = st.form_submit_button(
                "Access Live Dashboard",
                type="primary",
                width="stretch",
            )

            if submitted:
                creds = load_auth_credentials()
                if (
                    login_id.strip() == creds["login_id"]
                    and password == creds["password"]
                ):
                    st.session_state.authenticated = True
                    st.session_state.admin_user = login_id.strip()
                    st.rerun()
                else:
                    st.error(
                        "Invalid Login ID or Password. Please verify your credentials and try again."
                    )


def render_sidebar() -> None:
    """Render rate configuration, credential management, and session controls."""
    with st.sidebar:
        render_brand_lockup(centered=True, width_px=155, compact=True)
        st.markdown("---")
        st.caption(
            f"Signed in as **{st.session_state.admin_user}**  \n"
            f"IST: `{now_ist().strftime('%d %b %Y, %I:%M %p')}`"
        )

        with st.expander("Rate Configuration", expanded=True):
            st.number_input(
                "Base Coin Rate ($ per 1M coins)",
                min_value=0.01,
                step=0.10,
                format="%.2f",
                key="base_coin_rate",
            )
            st.number_input(
                "Exchange Rate (1 USD = ₹ INR)",
                min_value=1.0,
                step=0.50,
                format="%.2f",
                key="exchange_rate",
            )
            st.caption(
                f"Active Formula: `round(Coins × ${st.session_state.base_coin_rate:.2f}) × ₹{st.session_state.exchange_rate:g}`"
            )

        with st.expander("Change Credentials", expanded=False):
            with st.form("change_credentials_form", clear_on_submit=True):
                curr_pw = st.text_input("Current Password", type="password")
                new_id = st.text_input(
                    "New Login ID", value=load_auth_credentials()["login_id"]
                )
                new_pw = st.text_input("New Password", type="password")
                confirm_pw = st.text_input("Confirm New Password", type="password")
                save_creds = st.form_submit_button(
                    "Update Credentials",
                    type="primary",
                    width="stretch",
                )

                if save_creds:
                    active_creds = load_auth_credentials()
                    if curr_pw != active_creds["password"]:
                        st.error("Current password is incorrect.")
                    elif not new_id.strip():
                        st.error("New Login ID cannot be empty.")
                    elif len(new_pw) < 4:
                        st.error("New password must be at least 4 characters.")
                    elif new_pw != confirm_pw:
                        st.error("New passwords do not match.")
                    else:
                        save_auth_credentials(new_id.strip(), new_pw)
                        st.session_state.admin_user = new_id.strip()
                        st.success("Credentials updated and saved to auth_config.json.")

        st.markdown("---")
        if st.button("Logout", key="sidebar_logout_btn", width="stretch"):
            st.session_state.authenticated = False
            st.session_state.admin_user = ""
            st.rerun()


def render_header(df: pd.DataFrame) -> None:
    """Render top brand header with backup download buttons and Logout action."""
    col_brand, col_actions = st.columns([2.2, 1.4], vertical_alignment="center")

    with col_brand:
        c_logo, c_title = st.columns([0.9, 2.3], vertical_alignment="center")
        with c_logo:
            render_brand_lockup(centered=True, width_px=150, compact=True)
        with c_title:
            st.markdown(
                """
                <div style="padding-left:0.4rem;">
                    <div style="font-size:1.45rem;font-weight:800;color:#FFFFFF;line-height:1.2;">
                        Accounts &amp; Agency <span style="color:#F37021;">Live Tracking</span> Dashboard
                    </div>
                    <div style="color:#A3A3A3;font-size:0.86rem;margin-top:0.3rem;">
                        Real-time coin conversion, INR payout calculation &amp; permanent agency ledger
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )

    with col_actions:
        b1, b2, b3 = st.columns(3)
        csv_bytes = df.reindex(columns=LEDGER_COLUMNS).to_csv(
            index=False, encoding="utf-8-sig"
        ).encode("utf-8-sig")
        xlsx_bytes = build_excel_bytes(df)
        stamp = now_ist().strftime("%Y%m%d_%H%M")

        with b1:
            st.download_button(
                "Download CSV",
                data=csv_bytes,
                file_name=f"stream_ghar_ledger_{stamp}.csv",
                mime="text/csv",
                width="stretch",
            )
        with b2:
            st.download_button(
                "Download Excel",
                data=xlsx_bytes,
                file_name=f"stream_ghar_ledger_{stamp}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                width="stretch",
            )
        with b3:
            if st.button("Logout", key="header_logout_btn", width="stretch"):
                st.session_state.authenticated = False
                st.session_state.admin_user = ""
                st.rerun()

    st.markdown(
        '<hr style="border:none;border-top:1px solid #262626;margin:0.65rem 0 1rem 0;" />',
        unsafe_allow_html=True,
    )


def render_kpi_cards(df: pd.DataFrame) -> None:
    """Render the 4 live-updating KPI summary cards."""
    kpis = compute_kpis(df)
    c1, c2, c3, c4 = st.columns(4)

    cards = [
        (
            c1,
            "Total Coins Loaded",
            f"{kpis['total_coins_m']:.2f}M",
            f"{len(df)} ledger entr{'y' if len(df) == 1 else 'ies'}",
            "#FFFFFF",
        ),
        (
            c2,
            "Total Amount to be Paid (INR)",
            format_inr(kpis["total_amount_to_pay"]),
            "Calculated commission payable",
            "#FFFFFF",
        ),
        (
            c3,
            "Total Paid Amount (INR)",
            format_inr(kpis["total_paid"]),
            "Total settled across entries",
            "#22C55E",
        ),
        (
            c4,
            "Total Pending Balance (INR)",
            format_inr(kpis["total_pending"]),
            "Outstanding agency balance" if kpis["total_pending"] > 0 else "All balances settled",
            "#F37021" if kpis["total_pending"] > 0 else "#22C55E",
        ),
    ]

    for col, label, value, sub, val_color in cards:
        with col:
            st.markdown(
                f"""
                <div class="sg-kpi-card">
                    <div class="sg-kpi-label">{label}</div>
                    <div class="sg-kpi-value" style="color:{val_color};">{value}</div>
                    <div class="sg-kpi-sub">{sub}</div>
                </div>
                """,
                unsafe_allow_html=True,
            )


def render_manual_entry_panel(df: pd.DataFrame) -> None:
    """Render the live-calculating manual entry panel outside st.form for instant preview."""
    st.markdown(
        '<div class="sg-section-title">Manual Entry Panel (Live Calculation)</div>',
        unsafe_allow_html=True,
    )

    directory = get_agency_directory(df)
    agency_options = ["— New / Manual Agency —"] + sorted(directory.keys())
    if st.session_state.quick_agency_select not in agency_options:
        st.session_state.quick_agency_select = "— New / Manual Agency —"

    r1c1, r1c2, r1c3, r1c4 = st.columns([1.3, 0.9, 1.3, 1.0])
    with r1c1:
        st.selectbox(
            "Quick-Select Existing Agency",
            options=agency_options,
            key="quick_agency_select",
            on_change=on_quick_agency_change,
            help="Auto-fills Agency ID No. and latest Remaining Balance as Old Balance.",
        )
    with r1c2:
        entry_id = st.text_input("Entry ID No.", key="entry_id_input")
    with r1c3:
        agency_name = st.text_input(
            "Agency Name",
            key="agency_name_input",
            placeholder="e.g., Royal Voice Agency",
        )
    with r1c4:
        agency_id = st.text_input(
            "Agency ID No.",
            key="agency_id_input",
            placeholder="e.g., AG-104",
        )

    r2c1, r2c2, r2c3, r2c4, r2c5 = st.columns([1.0, 0.9, 1.0, 1.0, 1.0])
    with r2c1:
        entry_date = st.date_input("Date (IST)", key="entry_date_input")
    with r2c2:
        entry_time = st.time_input("Time (IST)", key="entry_time_input")
    with r2c3:
        coins_loaded = st.number_input(
            "Coins Loaded (in Millions)",
            min_value=0.0,
            step=0.5,
            format="%.2f",
            key="coins_loaded_input",
        )
    with r2c4:
        old_balance = st.number_input(
            "Old Balance (₹)",
            min_value=0.0,
            step=100.0,
            format="%.2f",
            key="old_balance_input",
        )
    with r2c5:
        paid_amount = st.number_input(
            "Paid Amount (₹)",
            min_value=0.0,
            step=100.0,
            format="%.2f",
            key="paid_amount_input",
        )

    calc = calculate_entry_metrics(
        coins_loaded=coins_loaded,
        base_coin_rate=st.session_state.base_coin_rate,
        exchange_rate=st.session_state.exchange_rate,
        old_balance=old_balance,
        paid_amount=paid_amount,
    )

    rem_color = "#22C55E" if calc["remaining_balance"] <= 0 else "#F37021"
    st.markdown(
        f"""
        <div class="sg-preview-banner">
            <div class="sg-preview-header">
                Live Preview &bull; Rate: ${st.session_state.base_coin_rate:.2f} / 1M &bull;
                1 USD = ₹{st.session_state.exchange_rate:g}
            </div>
            <div class="sg-preview-grid">
                <div class="sg-preview-item">
                    <div class="sg-preview-k">Exact USD</div>
                    <div class="sg-preview-v">${calc['exact_usd']:,.2f}</div>
                </div>
                <div class="sg-preview-item">
                    <div class="sg-preview-k">Rounded USD ($)</div>
                    <div class="sg-preview-v" style="color:#F37021;">${calc['rounded_usd']:,}</div>
                </div>
                <div class="sg-preview-item">
                    <div class="sg-preview-k">Amount to be Paid (₹)</div>
                    <div class="sg-preview-v">{format_inr(calc['amount_to_be_paid'])}</div>
                </div>
                <div class="sg-preview-item">
                    <div class="sg-preview-k">Total Payable (₹)</div>
                    <div class="sg-preview-v">{format_inr(calc['total_payable'])}</div>
                </div>
                <div class="sg-preview-item">
                    <div class="sg-preview-k">Remaining Balance (₹)</div>
                    <div class="sg-preview-v" style="color:{rem_color};">{format_inr(calc['remaining_balance'])}</div>
                </div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if st.button(
        "+ Add Entry to Live Tracker",
        type="primary",
        width="stretch",
        key="add_entry_btn",
    ):
        clean_id = entry_id.strip()
        clean_agency = agency_name.strip()
        clean_agency_id = agency_id.strip()

        existing_ids = set(df["ID No."].astype(str).str.strip().str.upper())
        if not clean_id:
            st.error("Please enter an Entry ID No. (e.g., SG-001).")
        elif clean_id.upper() in existing_ids:
            st.error(f"Entry ID '{clean_id}' already exists. Please use a unique ID No.")
        elif not clean_agency:
            st.error("Please enter an Agency Name.")
        elif not clean_agency_id:
            st.error("Please enter an Agency ID No. (e.g., AG-104).")
        elif coins_loaded <= 0 and paid_amount <= 0 and old_balance <= 0:
            st.error("Enter Coins Loaded (in Millions) or a settlement amount before adding.")
        else:
            dt_str = datetime.combine(entry_date, entry_time).strftime("%Y-%m-%d %H:%M")
            new_row = pd.DataFrame(
                [
                    {
                        "ID No.": clean_id,
                        "Agency Name": clean_agency,
                        "Agency ID No.": clean_agency_id,
                        "Date & Time": dt_str,
                        "Loaded (Coins)": format_coins_millions(coins_loaded),
                        "Exact USD ($)": calc["exact_usd"],
                        "Rounded USD ($)": calc["rounded_usd"],
                        "Commission / Amount to be Paid (₹)": calc["amount_to_be_paid"],
                        "Old Balance (₹)": round(float(old_balance), 2),
                        "Paid Amount (₹)": round(float(paid_amount), 2),
                        "Remaining Balance (₹)": calc["remaining_balance"],
                    }
                ]
            )
            updated_df = pd.concat([df, new_row], ignore_index=True)
            save_ledger(updated_df)
            st.session_state.ledger_df = updated_df

            # Schedule clean form reset before next render pass
            st.session_state._reset_entry_form = True
            st.toast(f"Added entry {clean_id} for {clean_agency}!", icon="✅")
            st.rerun()


def render_ledger_and_controls(df: pd.DataFrame) -> None:
    """Render search/filter bar, full persistent ledger, Settle action, and single-entry delete."""
    st.markdown(
        '<div class="sg-section-title">Transaction History Ledger</div>',
        unsafe_allow_html=True,
    )

    f1, f2 = st.columns([2.2, 1.0])
    with f1:
        search_query = st.text_input(
            "Search by Agency Name, Agency ID No., or Entry ID",
            placeholder="Type agency name, AG-104, or SG-001...",
            key="ledger_search_input",
        )
    with f2:
        status_filter = st.selectbox(
            "Payment Status",
            options=["All", "Pending Balance", "Fully Paid"],
            key="ledger_status_filter",
        )

    filtered_df = df.copy()
    if not filtered_df.empty:
        q = search_query.strip().lower()
        if q:
            mask = (
                filtered_df["Agency Name"].astype(str).str.lower().str.contains(q, na=False)
                | filtered_df["Agency ID No."].astype(str).str.lower().str.contains(q, na=False)
                | filtered_df["ID No."].astype(str).str.lower().str.contains(q, na=False)
            )
            filtered_df = filtered_df[mask]

        if status_filter == "Pending Balance":
            filtered_df = filtered_df[filtered_df["Remaining Balance (₹)"] > 0]
        elif status_filter == "Fully Paid":
            filtered_df = filtered_df[filtered_df["Remaining Balance (₹)"] <= 0]

    if filtered_df.empty:
        st.info(
            "No ledger entries match the current view. Add an entry above to start tracking."
        )
    else:
        display_df = filtered_df.iloc[::-1].copy()
        st.dataframe(
            display_df[LEDGER_COLUMNS],
            width="stretch",
            hide_index=True,
            column_config={
                "Exact USD ($)": st.column_config.NumberColumn(format="$%.2f"),
                "Rounded USD ($)": st.column_config.NumberColumn(format="$%d"),
                "Commission / Amount to be Paid (₹)": st.column_config.NumberColumn(
                    format="₹%.2f"
                ),
                "Old Balance (₹)": st.column_config.NumberColumn(format="₹%.2f"),
                "Paid Amount (₹)": st.column_config.NumberColumn(format="₹%.2f"),
                "Remaining Balance (₹)": st.column_config.NumberColumn(format="₹%.2f"),
            },
        )

    if df.empty:
        return

    # Quick Actions & Single-Entry Management (No Clear All / Bulk Delete allowed)
    act_col1, act_col2 = st.columns(2)

    with act_col1:
        with st.expander("Settle Full Balance (Quick Action)", expanded=True):
            pending_rows = df[df["Remaining Balance (₹)"] > 0]
            if pending_rows.empty:
                st.success("All entries are currently settled.")
            else:
                pending_options = {
                    f"{row['ID No.']} — {row['Agency Name']} (Pending: {format_inr(row['Remaining Balance (₹)'])})": str(
                        row["ID No."]
                    )
                    for _, row in pending_rows.iloc[::-1].iterrows()
                }
                selected_pending_label = st.selectbox(
                    "Select Pending Entry",
                    options=list(pending_options.keys()),
                    key="settle_entry_select",
                )
                target_id = pending_options[selected_pending_label]
                if st.button(
                    f"Settle Full Balance [{target_id}]",
                    type="primary",
                    width="stretch",
                    key="settle_full_btn",
                ):
                    idx = df.index[df["ID No."].astype(str) == target_id]
                    if len(idx) > 0:
                        i = idx[0]
                        total_due = float(
                            df.at[i, "Commission / Amount to be Paid (₹)"]
                        ) + float(df.at[i, "Old Balance (₹)"])
                        df.at[i, "Paid Amount (₹)"] = round(total_due, 2)
                        df.at[i, "Remaining Balance (₹)"] = 0.0
                        save_ledger(df)
                        st.session_state.ledger_df = df
                        st.toast(f"Entry {target_id} marked fully settled!", icon="✅")
                        st.rerun()

    with act_col2:
        with st.expander("Manage / Delete Single Entry", expanded=False):
            entry_options = {
                f"{row['ID No.']} — {row['Agency Name']} ({row['Loaded (Coins)']}, Rem: {format_inr(row['Remaining Balance (₹)'])})": str(
                    row["ID No."]
                )
                for _, row in df.iloc[::-1].iterrows()
            }
            selected_manage_label = st.selectbox(
                "Select Single Entry by ID No.",
                options=list(entry_options.keys()),
                key="manage_entry_select",
            )
            manage_id = entry_options[selected_manage_label]
            row_idx = df.index[df["ID No."].astype(str) == manage_id][0]
            row_data = df.loc[row_idx]

            new_paid = st.number_input(
                f"Update Paid Amount (₹) for {manage_id}",
                min_value=0.0,
                value=float(row_data["Paid Amount (₹)"]),
                step=100.0,
                format="%.2f",
                key=f"edit_paid_{manage_id}",
            )
            if st.button(
                f"Save Paid Amount [{manage_id}]",
                width="stretch",
                key=f"save_paid_btn_{manage_id}",
            ):
                total_payable = float(
                    row_data["Commission / Amount to be Paid (₹)"]
                ) + float(row_data["Old Balance (₹)"])
                df.at[row_idx, "Paid Amount (₹)"] = round(float(new_paid), 2)
                df.at[row_idx, "Remaining Balance (₹)"] = round(
                    total_payable - float(new_paid), 2
                )
                save_ledger(df)
                st.session_state.ledger_df = df
                st.toast(f"Updated Paid Amount for {manage_id}.", icon="✅")
                st.rerun()

            st.markdown(
                '<hr style="border:none;border-top:1px solid #262626;margin:0.75rem 0;" />',
                unsafe_allow_html=True,
            )
            confirm_del = st.checkbox(
                f"I understand this permanently removes only entry [{manage_id}]",
                key=f"confirm_del_chk_{manage_id}",
            )
            if st.button(
                f"Confirm Delete Entry [{manage_id}]",
                disabled=not confirm_del,
                width="stretch",
                key=f"delete_single_btn_{manage_id}",
            ):
                updated_df = df[df["ID No."].astype(str) != manage_id].reset_index(
                    drop=True
                )
                save_ledger(updated_df)
                st.session_state.ledger_df = updated_df
                st.session_state._sync_entry_id = True
                st.toast(f"Deleted single entry {manage_id}.", icon="🗑️")
                st.rerun()


# ---------------------------------------------------------------------------
# Entrypoint
# ---------------------------------------------------------------------------
def main() -> None:
    st.set_page_config(
        page_title="Stream Ghar — Accounts & Agency Live Tracking Dashboard",
        page_icon=str(LOGO_PATH) if LOGO_PATH.exists() else "🎧",
        layout="wide",
        initial_sidebar_state="expanded",
    )

    init_session_state()
    inject_global_css(authenticated=st.session_state.authenticated)

    if not st.session_state.authenticated:
        render_login_screen()
        return

    render_sidebar()
    df = st.session_state.ledger_df
    render_header(df)
    render_kpi_cards(df)
    render_manual_entry_panel(df)
    render_ledger_and_controls(df)


if __name__ == "__main__":
    main()
