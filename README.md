# Stream Ghar — Accounts & Agency Live Tracking Dashboard

**Tagline:** *YOUR VOICE, YOUR HOME*

A dark-themed, production-ready **Python + Streamlit** web application for tracking agency coin loads, real-time USD/INR conversions, settlements, and persistent transaction history—structured for immediate deployment on **Streamlit Community Cloud**.

---

## Repository Structure

```text
stream-ghar-streamlit/
├── .streamlit/
│   └── config.toml        # Custom Stream Ghar dark & tiger-orange theme
├── app.py                 # Main Streamlit app (auth gate, live engine, ledger)
├── logo.png               # Stream Ghar tiger-headphone emblem & wordmark
├── requirements.txt       # streamlit, pandas, openpyxl
├── .gitignore             # Excludes secrets.toml & local auth_config.json
└── README.md              # Local run & Streamlit Cloud deployment guide
```

---

## Features

- **Admin Authentication Gate:** Centered charcoal login screen (`#141414`) with `st.secrets["auth"]` support and automatic local fallback (`auth_config.json` defaulting to `admin` / `streamghar2026`), plus an in-app **Change Credentials** expander in the sidebar and **Logout** button.
- **4 Live KPI Summary Cards:** Dynamically calculates **Total Coins Loaded (M)**, **Total Amount to be Paid (INR)**, **Total Paid Amount (INR)**, and **Total Pending Balance (INR)**.
- **Real-Time Conversion Engine:**
  - `Exact USD = Coins Loaded (M) × Base Coin Rate ($9.10)`
  - `Rounded USD ($) = round(Exact USD)`
  - `Amount to be Paid (INR) = Rounded USD × Exchange Rate (₹95)`
  - `Total Payable (INR) = Amount to be Paid + Old Balance`
  - `Remaining Balance (INR) = Total Payable - Paid Amount`
- **Quick-Select Existing Agency:** Auto-fills `Agency ID No.` and carries forward the agency's latest `Remaining Balance (₹)` into `Old Balance (₹)`.
- **Persistent History & Safe Single-Entry Controls:**
  - Saves every entry to `ledger_history.csv`.
  - Search by Agency Name, Agency ID No., or Entry ID, and filter by Payment Status (`All`, `Pending Balance`, `Fully Paid`).
  - **Settle Full Balance** quick action for pending entries, single-entry Paid Amount editing, and **single-entry delete only** (with mandatory confirmation checkbox—no bulk wipe/reset button).
  - One-click **Download CSV** and **Download Excel (`.xlsx`)** backup exports in the header.

---

## Run Locally

1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
2. Start the Streamlit app:
   ```bash
   streamlit run app.py
   ```
3. Default local credentials (auto-created in `auth_config.json`):
   - **Login ID:** `admin`
   - **Password:** `streamghar2026`

---

## Deploy on Streamlit Community Cloud (`share.streamlit.io`)

1. **Push to GitHub:**
   Create a GitHub repository and push all files (`app.py`, `requirements.txt`, `logo.png`, `.streamlit/config.toml`, `README.md`, `.gitignore`).

2. **Create App on Streamlit Cloud:**
   - Go to [share.streamlit.io](https://share.streamlit.io) and sign in with GitHub.
   - Click **New app**.
   - Select your repository, branch (e.g., `main`), and set **Main file path** to `app.py`.

3. **Configure Secrets (Recommended for Production Auth):**
   - Before or after deploying, open **App settings → Secrets** in Streamlit Cloud and add:
     ```toml
     [auth]
     login_id = "admin"
     password = "your-strong-password-here"
     ```
   - Click **Save**. The login gate reads `st.secrets["auth"]` automatically.

4. **Click Deploy!**
   Your Stream Ghar dashboard will launch with the custom dark & tiger-orange theme.

> **Backup Tip:** Streamlit Community Cloud containers are ephemeral across sleep/redeploy cycles. Use the **Download CSV** or **Download Excel** buttons in the top-right header regularly to keep an offline backup of `ledger_history.csv`.
