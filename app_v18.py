import streamlit as st
import pandas as pd
from truck_routing_v18 import TariffEngine
import folium
from streamlit_folium import st_folium
import traceback
import logging
from datetime import datetime
import io  # ✅ ADDED for Excel export

logging.basicConfig(
    filename="debug.log",
    level=logging.ERROR,
    format="%(asctime)s - %(levelname)s - %(message)s"
)

st.set_page_config(page_title="Araç Planlama v18", layout="wide")
st.title("🚚 Araç Planlama (v18)")

# -----------------------
# Sol Menü (Sidebar)
# -----------------------
st.sidebar.header("⚙️ Parametreler")

data_file = st.sidebar.file_uploader("🔴 TruckRoutingData.xlsx Yükle *", type=["xlsx"])
demand_file = st.sidebar.file_uploader("🔴 TruckRoutingDemands.xlsx Yükle *", type=["xlsx"])

# Tarih seçimi (GG.AA.YYYY göster, içerde YYYY-AA-GG kullan)
date_str = ""
date_display = None
if demand_file:
    try:
        tmp_demands = pd.read_excel(demand_file, sheet_name="Demands")
        tmp_demands["date"] = pd.to_datetime(tmp_demands["date"], errors="coerce")
        available_dates = sorted(tmp_demands["date"].dropna().dt.date.unique())

        display_to_iso = {d.strftime("%d.%m.%Y"): d.strftime("%Y-%m-%d") for d in available_dates}
        options_display = list(display_to_iso.keys())

        if options_display:
            date_display = st.sidebar.selectbox("🔴 Talep Tarihi (GG.AA.YYYY) *", options_display)
            date_str = display_to_iso[date_display]
        else:
            st.sidebar.error("Talep dosyasında geçerli tarih bulunamadı.")
    except Exception:
        st.sidebar.error("Talep dosyasından tarih okunamadı. (Sayfa: Demands, Kolon: date)")
else:
    st.sidebar.info("Tarih seçmek için önce talep dosyasını yükleyin.")

strategy = st.sidebar.selectbox("Yöntem", ["Greedy (Basit)", "OR-Tools VRP (Optimizasyon)"])
max_stops = st.sidebar.number_input("Araç başına maksimum durak", min_value=1, max_value=10, value=3)
fixed_cost = st.sidebar.number_input("Araç sabit maliyeti (opsiyonel)", min_value=0, value=0)

run_button = st.sidebar.button("▶️ Planlamayı Çalıştır")

# -----------------------
# Çalıştırma Mantığı
# -----------------------
if run_button:

    if not data_file or not demand_file or not date_str:
        st.error("🔴 Lütfen zorunlu alanları doldurun/yükleyin ve tekrar deneyin.")
        st.stop()

    try:
        eng = TariffEngine(data_file, demand_file)
        eng.params["max_stops_per_truck"] = max_stops
        eng.params["vehicle_fixed_cost"] = fixed_cost

        if strategy.startswith("Greedy"):
            plan = eng.allocate_greedy(date_str)
        else:
            plan = eng.optimize_with_ortools(date_str)

        if not plan:
            st.warning("Seçili tarih için plan üretilemedi. Talep verisini kontrol edin.")
            st.stop()

        summary = eng.multi_truck_costs(plan)

        st.session_state["summary"] = summary
        st.session_state["plan"] = plan
        st.session_state["engine"] = eng
        st.session_state["date_str"] = date_str
        st.session_state["date_display"] = date_display
        st.session_state["strategy"] = strategy

        st.session_state["missing_tariffs"] = sorted(list(getattr(eng, "missing_tariffs", set())))

    except Exception:
        logging.error(traceback.format_exc())
        st.error("❌ Hata Detayı (Traceback):")
        st.code(traceback.format_exc())
        st.stop()

# -----------------------
# Sonuçlar (Sekmeler)
# -----------------------
if "summary" in st.session_state:

    summary = st.session_state["summary"]
    plan = st.session_state["plan"]
    eng = st.session_state["engine"]
    date_str = st.session_state["date_str"]
    date_display = st.session_state.get("date_display", None)
    strategy = st.session_state["strategy"]
    missing_tariffs = st.session_state.get("missing_tariffs", [])

    shown_date = date_display if date_display else date_str

    st.subheader(f"📅 {shown_date} — {strategy}")

    tab_ozet, tab_maliyet, tab_istisna, tab_harita = st.tabs(
        ["📋 Özet", "🧾 Maliyet Kırılımı", "⚠️ İstisnalar", "🗺️ Harita"]
    )

    # -----------------------
    # SEKME 1: ÖZET
    # -----------------------
    with tab_ozet:
        core_cols = ["truck", "stops", "total_pallets", "utilization_%", "total_cost", "route"]
        core_cols = [c for c in core_cols if c in summary.columns]

        ozet_df = summary[core_cols].copy()

        # ✅ ADDED: Excel export button (Özet)
        output = io.BytesIO()
        with pd.ExcelWriter(output, engine="openpyxl") as writer:
            ozet_df.to_excel(writer, sheet_name="Ozet", index=False)

        file_date = shown_date.replace("/", ".").replace("-", ".")
        if file_date == date_str:
            # if shown_date is ISO, convert to DD.MM.YYYY for filename
            try:
                file_date = datetime.strptime(date_str, "%Y-%m-%d").strftime("%d.%m.%Y")
            except Exception:
                file_date = shown_date

        st.download_button(
            label="📥 Özet (Excel) indir",
            data=output.getvalue(),
            file_name=f"Ozet_{file_date}_v18.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

        st.dataframe(ozet_df, width="stretch")

        total_cost = float(summary["total_cost"].sum()) if "total_cost" in summary.columns else 0.0
        total_pallets = int(summary["total_pallets"].sum()) if "total_pallets" in summary.columns else 0
        avg_util = round(float(summary["utilization_%"].mean()), 1) if "utilization_%" in summary.columns else 0.0
        total_trucks = int(summary["truck"].nunique()) if "truck" in summary.columns else len(summary)

        c1, c2, c3, c4 = st.columns(4)
        c1.metric("💰 Toplam Maliyet", f"{total_cost:,.2f}")
        c2.metric("📦 Toplam Palet", f"{total_pallets}")
        c3.metric("📈 Ortalama Doluluk %", f"{avg_util}")
        c4.metric("🚚 Araç Sayısı", f"{total_trucks}")

    # -----------------------
    # SEKME 2: MALİYET KIRILIMI
    # -----------------------
    with tab_maliyet:
        base_sum = float(summary["base_cost"].sum()) if "base_cost" in summary.columns else None
        stop_sum = float(summary["add_stop_cost"].sum()) if "add_stop_cost" in summary.columns else None
        km_sum = float(summary["extra_km_cost"].sum()) if "extra_km_cost" in summary.columns else None
        total_cost = float(summary["total_cost"].sum()) if "total_cost" in summary.columns else 0.0

        if base_sum is not None and stop_sum is not None and km_sum is not None:
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Ana Maliyet (Base)", f"{base_sum:,.2f}")
            c2.metric("Ek Durak Maliyeti", f"{stop_sum:,.2f}")
            c3.metric("Ek KM Maliyeti", f"{km_sum:,.2f}")
            c4.metric("Toplam", f"{total_cost:,.2f}")

            totals_df = pd.DataFrame([{
                "ana_maliyet_toplam": round(base_sum, 2),
                "ek_durak_toplam": round(stop_sum, 2),
                "ek_km_toplam": round(km_sum, 2),
                "toplam_maliyet": round(total_cost, 2),
            }])
            st.caption("Günlük toplamlar (maliyet kırılımı)")
            st.dataframe(totals_df, width="stretch")
        else:
            st.info("Maliyet kırılımı kolonları özet tablosunda bulunamadı.")

        breakdown_cols = [
            "base_cost", "add_stop_cost", "extra_km_price",
            "baseline_km", "route_km", "extra_km_chargeable", "extra_km_cost"
        ]
        breakdown_cols = [c for c in breakdown_cols if c in summary.columns]

        with st.expander("📌 Araç bazlı maliyet kırılımı tablosu", expanded=True):
            if breakdown_cols:
                detail_cols = ["truck", "stops", "total_pallets"] + breakdown_cols + ["total_cost", "route"]
                detail_cols = [c for c in detail_cols if c in summary.columns]
                st.dataframe(summary[detail_cols], width="stretch")
            else:
                st.warning("Maliyet kırılımı kolonları bulunamadı.")

    # -----------------------
    # SEKME 3: İSTİSNALAR
    # -----------------------
    with tab_istisna:
        if missing_tariffs:
            st.warning(
                "⚠️ Bu depolar için Tarife bulunamadı (1000 TL varsayılan maliyet kullanıldı):\n\n"
                + "\n".join([f"- {x}" for x in missing_tariffs])
            )
        else:
            st.success("✅ Tarife bulunamayan depo yok.")

    # -----------------------
    # SEKME 4: HARİTA
    # -----------------------
    with tab_harita:
        depot = eng.depot_name
        depot_row = eng.wh[eng.wh["wh_name"] == depot].iloc[0]
        center_lat = depot_row.get("latitude", 39.0)
        center_lon = depot_row.get("longitude", 35.0)

        fmap = folium.Map(
            location=[center_lat, center_lon],
            zoom_start=6,
            tiles="cartodbpositron"
        )

        folium.Marker(
            [center_lat, center_lon],
            tooltip="Merkez (Depot)",
            icon=folium.Icon(color="red", icon="home", prefix="fa")
        ).add_to(fmap)

        route_colors = ["darkred", "darkblue", "darkgreen", "purple", "black"]

        for i, (truck, stops) in enumerate(plan.items()):
            color = route_colors[i % len(route_colors)]
            coords = []

            for wh in stops:
                if wh in eng.wh_by_name:
                    row = eng.wh_by_name[wh]
                    lat, lon = row.get("latitude"), row.get("longitude")
                    if pd.notna(lat) and pd.notna(lon):
                        coords.append((lat, lon))
                        folium.Marker(
                            [lat, lon],
                            tooltip=f"{truck} → {wh}",
                            icon=folium.Icon(color="blue", icon="truck", prefix="fa")
                        ).add_to(fmap)

            if coords:
                coords = [(center_lat, center_lon)] + coords
                folium.PolyLine(
                    coords,
                    color=color,
                    weight=5,
                    opacity=0.9
                ).add_to(fmap)

        st_folium(fmap, width=900, height=600)
