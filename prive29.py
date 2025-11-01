import streamlit as st
import pandas as pd
import numpy as np
import datetime
import requests
import xml.etree.ElementTree as ET
import plotly.graph_objects as go
import io
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
from reportlab.lib.pagesizes import letter
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet

# -------------------------
# ECB exchange rate fetch
# -------------------------
default_rate = 10.90
use_fallback = False
try:
    r = requests.get("https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml", timeout=5)
    r.raise_for_status()
    tree = ET.fromstring(r.content)
    ns = {'gesmes': 'http://www.gesmes.org/xml/2002-08-01',
          'ecb': 'http://www.ecb.int/vocabulary/2002-08-01/eurofxref'}
    cube = tree.find('.//ecb:Cube/ecb:Cube/ecb:Cube[@currency="SEK"]', ns)
    if cube is not None and 'rate' in cube.attrib:
        sek_to_eur = float(cube.attrib['rate'])
        use_fallback = False
    else:
        sek_to_eur = default_rate
        use_fallback = True
except Exception:
    sek_to_eur = default_rate
    use_fallback = True

# -------------------------
# Page config & title
# -------------------------
st.set_page_config(page_title="🇸🇪 Withdrawal Strategy", layout="wide")
st.title("🇸🇪 Withdrawal Strategy with Capital Gains Tax (Sweden)")
st.markdown("""
Simulate yearly portfolio evolution when withdrawing a **net amount** each year, adjusted for inflation.
Capital gains tax is applied to realized profits only.
""")

# -------------------------
# Sidebar inputs
# -------------------------
with st.sidebar:
    st.header("Input Parameters")
    net_start_capital = st.number_input("Net invested capital (EUR)", value=1_000_000, step=50_000, format="%d")
    current_market_value = st.number_input("Current market value (EUR)", value=1_200_000, step=50_000, format="%d")
    annual_return = st.number_input("Average annual return (%)", value=5.0, step=0.5)/100
    inflation = st.number_input("Inflation (%)", value=2.0, step=0.5)/100
    tax_rate = st.number_input("Capital gains tax (%)", value=30.0, step=1.0)/100
    years = st.number_input("Simulation period (years)", value=35, step=1)
    st.markdown(f"**Exchange rate (EUR → SEK):** {sek_to_eur:.4f} {'(fallback)' if use_fallback else '(API)'}")
    st.checkbox("Show amounts in SEK", key="show_sek")

use_sek_display = st.session_state.get("show_sek", False)
currency_label = "SEK" if use_sek_display else "€"

def display_currency(value):
    if use_sek_display:
        return f"{int(round(value * sek_to_eur)):,} SEK"
    else:
        return f"{int(round(value)):,} €"

# -------------------------
# Simulation function
# -------------------------
def run_withdrawal_simulation(net_start, current_val, annual_ret, infl, net_wd, tax, yrs):
    invested_capital = float(net_start)
    current_value = float(current_val)
    profit = max(current_value - invested_capital, 0.0)
    value = invested_capital + profit
    net_wd = float(net_wd)
    data = []
    current_year = datetime.date.today().year

    data.append({
        "Year": current_year,
        "Start Value": current_value,
        "Gross Withdrawal": None,
        "Tax Paid": None,
        "Net Withdrawal": None,
        "End Value": current_value,
        "Remaining Capital": invested_capital,
        "Remaining Profit": profit
    })

    for i in range(1, int(yrs)+1):
        year = current_year + i
        profit = profit*(1+annual_ret) + invested_capital*annual_ret
        value = invested_capital + profit
        profit_frac = profit / value if value > 0 else 0.0
        denom = 1 - tax*profit_frac
        gross_wd = net_wd/denom if denom>0 else value
        tax_paid = gross_wd*profit_frac*tax
        withdrawn_profit = gross_wd*profit_frac
        withdrawn_capital = gross_wd*(1-profit_frac)
        profit -= withdrawn_profit
        invested_capital -= withdrawn_capital
        if invested_capital<0: invested_capital=0
        value = invested_capital+profit

        data.append({
            "Year": year,
            "Start Value": value/(1+annual_ret),
            "Gross Withdrawal": gross_wd,
            "Tax Paid": tax_paid,
            "Net Withdrawal": net_wd,
            "End Value": value,
            "Remaining Capital": invested_capital,
            "Remaining Profit": profit
        })
        net_wd *= (1+infl)
        if value<=0.5: break

    return pd.DataFrame(data)

# -------------------------
# Layout columns
# -------------------------
col_left, col_right = st.columns([1,2])

# -------------------------
# Left column: Withdrawal Options + Portfolio Parameters
# -------------------------
with col_left:
    st.subheader("Withdrawal Options")
    auto_calc = st.checkbox("Automatically calculate net withdrawal")
    if auto_calc:
        st.markdown('<div style="background-color:#d1ecf1; color:#0c5460; padding:4px; border-radius:5px; font-size:13px;">🔹 Net withdrawal automatically calculated to deplete capital.</div>', unsafe_allow_html=True)
    else:
        st.number_input("Net annual withdrawal (EUR)", value=50_000, step=1_000, format="%d", key="manual_net_wd_input")
    
    st.markdown("<br>", unsafe_allow_html=True)
    st.subheader("Portfolio Parameters")
    st.markdown(f"**Net invested capital:** {display_currency(net_start_capital)}  ")
    st.markdown(f"**Current market value:** {display_currency(current_market_value)}  ")
    st.markdown(f"**Average annual return:** {annual_return*100:.1f}%  ")
    st.markdown(f"**Inflation:** {inflation*100:.1f}%  ")
    st.markdown(f"**Capital gains tax:** {tax_rate*100:.1f}%  ")
    st.markdown(f"**Simulation period:** {years} years  ")
    st.markdown(f"**Exchange rate (EUR → SEK):** {sek_to_eur:.4f} {'(fallback)' if use_fallback else '(API)'}")

# -------------------------
# Compute net withdrawal
# -------------------------
if auto_calc:
    low, high = 0.0, max(current_market_value, net_start_capital)*2
    tol = 1.0
    cs, ns = float(current_market_value), float(net_start_capital)
    computed_net = None if cs>0 else 0
    if computed_net is None:
        for _ in range(100):
            mid = (low+high)/2
            df_tmp = run_withdrawal_simulation(ns, cs, annual_return, inflation, mid, tax_rate, years)
            end_val = df_tmp["End Value"].iloc[-1]
            if end_val>0: low=mid
            else: high=mid
            if (high-low)<=tol: break
        computed_net=(low+high)/2
    net_withdrawal_to_use = computed_net
else:
    net_withdrawal_to_use = float(st.session_state.get("manual_net_wd_input",50_000))

# -------------------------
# Run simulation
# -------------------------
df = run_withdrawal_simulation(net_start_capital, current_market_value, annual_return, inflation, net_withdrawal_to_use, tax_rate, years)

# -------------------------
# Format table
# -------------------------
df_display = df.copy()
for col in ["Start Value","Gross Withdrawal","Tax Paid","Net Withdrawal","End Value","Remaining Capital","Remaining Profit"]:
    if col in df_display.columns:
        df_display[col] = pd.to_numeric(df_display[col], errors='coerce').fillna(0)
        if use_sek_display: df_display[col]=(df_display[col]*sek_to_eur).round(0).astype(int)
        else: df_display[col]=df_display[col].round(0).astype(int)
df_display.rename(columns={c:f"{c} ({currency_label})" for c in df_display.columns if c!="Year"}, inplace=True)

# -------------------------
# Right column: dashboard, table, graph, download
# -------------------------
with col_right:
    # Compact dashboard
    total_tax = df_display[f"Tax Paid ({currency_label})"].sum()
    end_cap = df_display[f"End Value ({currency_label})"].iloc[-1]
    st.markdown(f"""
    <div style="display:flex; justify-content:space-around; background:#f8f9fa; padding:6px; border-radius:6px; margin-bottom:8px;">
        <div style="text-align:center;"><div style="font-size:12px;">📊 Current Market Value</div><div style="font-weight:bold;">{display_currency(current_market_value)}</div></div>
        <div style="text-align:center;"><div style="font-size:12px;">💰 Starting Capital</div><div style="font-weight:bold;">{display_currency(net_start_capital)}</div></div>
        <div style="text-align:center;"><div style="font-size:12px;">📈 End Capital</div><div style="font-weight:bold;">{display_currency(end_cap)}</div></div>
        <div style="text-align:center;"><div style="font-size:12px;">🧾 Capital Gains Tax</div><div style="font-weight:bold;">{display_currency(total_tax)}</div></div>
    </div>
    """, unsafe_allow_html=True)

    # Table
    st.subheader("Results Table")
    def highlight(val,col_name):
        if "Net Withdrawal" in col_name and val>0: return 'background-color: lightgreen'
        if "End Value" in col_name and val<=0: return 'background-color: #f8d7da; color:#721c24'
        return ''

    styler = df_display.style
    for c in df_display.columns:
        styler = styler.applymap(lambda v, col=c: highlight(v, col), subset=[c])

    # Kopjes kleiner en vet
    styler = styler.set_table_styles([
        {'selector':'th', 'props':[('font-size','10pt'), ('font-weight','bold'), ('text-align','center')]},
        {'selector':'td', 'props':[('font-size','9pt'), ('text-align','center')]},
    ])

    st.dataframe(styler, use_container_width=True, height=400)

    # Plotly graph
    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=df_display["Year"],
        y=df_display[f"End Value ({currency_label})"],
        mode='lines+markers',
        name='Portfolio',
        line=dict(color='#007bff'),
        hovertemplate='%{y:,.0f} '+currency_label+'<br>Year %{x}<extra></extra>'
    ))
    fig.add_trace(go.Scatter(
        x=df_display["Year"],
        y=df_display[f"Net Withdrawal ({currency_label})"],
        mode='lines+markers',
        name='Net Withdrawal',
        line=dict(color='#28a745', dash='dash'),
        hovertemplate='%{y:,.0f} '+currency_label+'<br>Year %{x}<extra></extra>'
    ))
    fig.update_layout(
        title="Portfolio & Withdrawals",
        xaxis_title="Year",
        yaxis_title=f"Amount ({currency_label})",
        hovermode='x unified',
        template='plotly_white',
        height=450
    )
    st.plotly_chart(fig, use_container_width=True)

    # Download buttons
    col_pdf, col_csv = st.columns(2)
    with col_csv:
        st.download_button("📄 Download CSV", df_display.to_csv(index=False).encode('utf-8'), "withdrawal_simulation.csv","text/csv")
    with col_pdf:
        buf=io.BytesIO()
        doc=SimpleDocTemplate(buf,pagesize=letter)
        elems=[]
        elems.append(Paragraph("Withdrawal Simulation", getSampleStyleSheet()['Heading2']))
        elems.append(Spacer(1,8))
        table_data=[df_display.columns.tolist()]+df_display.values.tolist()
        tbl=Table(table_data,repeatRows=1)
        tbl.setStyle(TableStyle([
            ('ALIGN',(0,0),(-1,-1),'CENTER'),
            ('FONTNAME',(0,0),(-1,0),'Helvetica-Bold'),
            ('FONTSIZE',(0,0),(-1,-1),8),
            ('GRID',(0,0),(-1,-1),0.3,colors.black)
        ]))
        elems.append(tbl)
        doc.build(elems)
        buf.seek(0)
        st.download_button("📄 Download PDF", buf, "withdrawal_simulation.pdf","application/pdf")

