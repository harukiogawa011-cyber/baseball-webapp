import streamlit as st
import pandas as pd
import numpy as np
import requests
import base64
import json
import os

st.set_page_config(page_title="総合野球データ分析アプリ", page_icon="⚾", layout="wide")

BAT_CSV = "team_batting.csv"
PIT_CSV = "team_pitching.csv"
YEARS_LIST = [2026, 2025, 2024, 2023, 2022]

# ==========================================
# GitHub 自動セーブ・読み込み機能
# ==========================================
def github_configured():
    return (
        "GITHUB_TOKEN" in st.secrets
        and "GITHUB_REPO" in st.secrets
        and bool(st.secrets["GITHUB_TOKEN"])
        and bool(st.secrets["GITHUB_REPO"])
    )

def sync_to_github(filename, df):
    """DataFrameをCSV文字列にしてGitHubリポジトリへ自動保存（コミット）する"""
    if not github_configured():
        return False, "GitHub自動セーブ設定（Secrets）が未設定のため、一時保存のみ行いました。"

    token = st.secrets["GITHUB_TOKEN"].strip()
    repo = st.secrets["GITHUB_REPO"].strip()
    folder = st.secrets.get("GITHUB_FOLDER", "my_webapp").strip("/")
    file_path = f"{folder}/{filename}" if folder else filename

    url = f"https://api.github.com/repos/{repo}/contents/{file_path}"
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
    }

    # 既存ファイルのSHA（更新に必要なID）を取得
    sha = None
    get_res = requests.get(url, headers=headers, timeout=10)
    if get_res.status_code == 200:
        sha = get_res.json().get("sha")

    csv_text = df.to_csv(index=False, encoding="utf-8-sig")
    content_b64 = base64.b64encode(csv_text.encode("utf-8-sig")).decode("utf-8")

    payload = {
        "message": f"Auto-save {filename}",
        "content": content_b64,
    }
    if sha:
        payload["sha"] = sha

    put_res = requests.put(url, headers=headers, data=json.dumps(payload), timeout=10)
    if put_res.status_code in [200, 201]:
        return True, "GitHubへ自動セーブ完了（再起動しても消えません）"
    else:
        return False, f"GitHub保存エラー ({put_res.status_code}): {put_res.text}"

def load_batting():
    cols = ["年度", "選手名", "試合", "打数", "安打", "二塁打", "三塁打", "本塁打", "打点", "盗塁", "四死球", "犠飛", "打率", "出塁率", "長打率", "OPS"]
    if os.path.exists(BAT_CSV):
        df = pd.read_csv(BAT_CSV)
        if "年度" not in df.columns:
            df.insert(0, "年度", 2026)
        if "盗塁" not in df.columns:
            # 打点の後ろに盗塁列を追加
            idx = df.columns.get_loc("打点") + 1 if "打点" in df.columns else len(df.columns)
            df.insert(idx, "盗塁", 0)
        return df
    return pd.DataFrame(columns=cols)

def save_batting(df):
    df.to_csv(BAT_CSV, index=False, encoding="utf-8-sig")
    return sync_to_github(BAT_CSV, df)

def load_pitching():
    cols = ["年度", "投手名", "登板", "勝利", "敗戦", "投球回", "自責点", "被安打", "与四球", "奪三振", "防御率", "WHIP", "奪三振率", "K/BB"]
    if os.path.exists(PIT_CSV):
        df = pd.read_csv(PIT_CSV)
        if "年度" not in df.columns:
            df.insert(0, "年度", 2026)
        return df
    return pd.DataFrame(columns=cols)

def save_pitching(df):
    df.to_csv(PIT_CSV, index=False, encoding="utf-8-sig")
    return sync_to_github(PIT_CSV, df)

# ==========================================
# 打撃・投手指標計算ヘルパー
# ==========================================
def calc_batting_metrics(ab, h, d2, d3, hr, bb, sf):
    singles = max(0, h - (d2 + d3 + hr))
    total_bases = singles + (d2 * 2) + (d3 * 3) + (hr * 4)
    avg = round(h / ab, 3) if ab > 0 else 0.0
    obp_denom = ab + bb + sf
    obp = round((h + bb) / obp_denom, 3) if obp_denom > 0 else 0.0
    slg = round(total_bases / ab, 3) if ab > 0 else 0.0
    ops = round(obp + slg, 3)
    return singles, avg, obp, slg, ops

def calc_pitching_metrics(ip, er, h, bb, so):
    era = round((er * 9) / ip, 2) if ip > 0 else 0.0
    whip = round((h + bb) / ip, 2) if ip > 0 else 0.0
    k9 = round((so * 9) / ip, 2) if ip > 0 else 0.0
    k_bb = round(so / bb, 2) if bb > 0 else float(so)
    return era, whip, k9, k_bb

# ==========================================
# MLB公式API（軽量版）
# ==========================================
@st.cache_data(ttl=3600)
def get_mlb_player_by_id(player_id):
    url = f"https://statsapi.mlb.com/api/v1/people/{player_id}"
    params = {"hydrate": "currentTeam,stats(group=[hitting,pitching],type=[yearByYear])"}
    res = requests.get(url, params=params, timeout=8)
    res.raise_for_status()
    people = res.json().get("people", [])
    return people[0] if people else None

@st.cache_data(ttl=3600)
def search_mlb_player(name_query):
    url = "https://statsapi.mlb.com/api/v1/people/search"
    params = {"names": name_query, "sportIds": 1, "hydrate": "currentTeam,stats(group=[hitting,pitching],type=[yearByYear])"}
    res = requests.get(url, params=params, timeout=8)
    res.raise_for_status()
    return res.json().get("people", [])

@st.cache_data(ttl=3600)
def get_league_distribution(season, group="hitting"):
    url = "https://statsapi.mlb.com/api/v1/stats"
    params = {
        "stats": "season",
        "group": group,
        "season": season,
        "sportIds": 1,
        "limit": 300,
        "playerPool": "Qualified"
    }
    res = requests.get(url, params=params, timeout=8)
    res.raise_for_status()
    splits = res.json().get("stats", [{}])[0].get("splits", [])
    return pd.DataFrame([s.get("stat", {}) for s in splits])

def calc_percentile(series, val, higher_is_better=True):
    s = pd.to_numeric(series, errors="coerce").dropna()
    if s.empty or pd.isna(val):
        return 50
    pct = (s < val).mean() * 100 if higher_is_better else (s > val).mean() * 100
    return int(np.clip(round(pct), 1, 99))

MLB_PLAYERS = {
    "大谷 翔平 (Shohei Ohtani)": 660271,
    "アーロン・ジャッジ (Aaron Judge)": 592450,
    "ムーキー・ベッツ (Mookie Betts)": 605141,
    "フレディ・フリーマン (Freddie Freeman)": 518692,
    "フアン・ソト (Juan Soto)": 665742,
    "鈴木 誠也 (Seiya Suzuki)": 673548,
    "吉田 正尚 (Masataka Yoshida)": 807799,
    "ロイス・ルイス (Royce Lewis)": 668904,
    "ボビー・ウィットJr. (Bobby Witt Jr.)": 677951,
    "ガナー・ヘンダーソン (Gunnar Henderson)": 683002,
    "ブライス・ハーパー (Bryce Harper)": 547180,
    "マイク・トラウト (Mike Trout)": 545361,
    "山本 由伸 (Yoshinobu Yamamoto)": 808967,
    "今永 昇太 (Shota Imanaga)": 684007,
    "ダルビッシュ 有 (Yu Darvish)": 506433,
    "菊池 雄星 (Yusei Kikuchi)": 579328,
    "千賀 滉大 (Kodai Senga)": 673540,
    "タリック・スクーバル (Tarik Skubal)": 669373,
    "ポール・スキーンズ (Paul Skenes)": 694973,
    "🔍 その他（名前を入力して検索）": None
}

# ==========================================
# 左側サイドバーメニュー
# ==========================================
st.sidebar.title("⚾ 野球データアプリ")
if github_configured():
    st.sidebar.success("☁️ 自動セーブON（GitHub連携中）")
else:
    st.sidebar.warning("⚠️ 自動セーブ未設定（一時保存モード）")
st.sidebar.markdown("---")

page = st.sidebar.radio(
    "📑 メニュー一覧",
    [
        "🏠 ホーム（目次）",
        "🏏 打撃入力・計算＆登録",
        "⚾ 投手入力・計算＆登録",
        "📋 チーム成績ランキング一覧",
        "⚙️ 選手データの削除・名前変更",
        "🌎 MLB選手分析"
    ]
)

# ==========================================
# 0. ホーム（目次）
# ==========================================
if page == "🏠 ホーム（目次）":
    st.title("⚾ 総合野球データ分析＆チーム管理アプリ")
    st.write("左側のメニューから使いたい機能を選んでください。")
    st.markdown("---")

    df_b_now = load_batting()
    df_p_now = load_pitching()
    c1, c2 = st.columns(2)
    c1.metric("登録済み野手データ数（延べ）", f"{len(df_b_now)} 件")
    c2.metric("登録済み投手データ数（延べ）", f"{len(df_p_now)} 件")

    st.markdown("---")
    st.subheader("📑 機能ガイド（左メニューから選択）")

    col1, col2 = st.columns(2)
    with col1:
        st.info("**🏏 打撃入力・計算＆登録**\n\n盗塁を含む打撃成績を「累計加算」または「通算上書き」で自動計算＆自動セーブします。")
        st.info("**⚾ 投手入力・計算＆登録**\n\n登板成績を「累計加算」または「通算上書き」で自動計算＆自動セーブします。")
        st.warning("**⚙️ 選手データの削除・名前変更**\n\n間違えて登録した選手名の変更や、不要なデータの削除ができます。")
    with col2:
        st.success("**📋 チーム成績ランキング一覧**\n\n年度を指定して、打率・OPS・本塁打・盗塁・防御率などのランキングとグラフを表示します。")
        st.success("**🌎 MLB選手分析**\n\nMLB選手を選択し、年度別成績表とリーグ内パーセンタイル順位（1〜99）を表示します。")

# ==========================================
# 1. 打撃入力・計算＆登録（盗塁追加・累計加算・自動セーブ）
# ==========================================
elif page == "🏏 打撃入力・計算＆登録":
    st.title("🏏 チーム打撃成績シミュレーター＆登録")
    df_b_existing = load_batting()

    input_mode = st.radio(
        "入力モードを選択",
        ["➕ 今日の試合成績を足し算（累計加算）", "🔄 通算成績を上書き修正"],
        horizontal=True
    )
    is_add_mode = (input_mode == "➕ 今日の試合成績を足し算（累計加算）")

    col_input, col_result = st.columns([1, 2])

    with col_input:
        target_year = st.selectbox("登録する年度", YEARS_LIST)
        df_year_b = df_b_existing[df_b_existing["年度"] == target_year] if not df_b_existing.empty else pd.DataFrame()
        existing_names = df_year_b["選手名"].tolist() if not df_year_b.empty else []

        select_mode = st.selectbox("選手を選択", ["➕ 新規選手を追加する"] + existing_names)
        existing_row = None

        if select_mode == "➕ 新規選手を追加する":
            b_name = st.text_input("新しい選手名", "選手A")
            if is_add_mode:
                def_g, def_ab, def_h, def_2b, def_3b, def_hr, def_rbi, def_sb, def_bb, def_sf = 1, 4, 1, 0, 0, 0, 0, 0, 0, 0
            else:
                def_g, def_ab, def_h, def_2b, def_3b, def_hr, def_rbi, def_sb, def_bb, def_sf = 20, 60, 18, 4, 1, 2, 12, 3, 8, 1
        else:
            b_name = select_mode
            existing_row = df_year_b[df_year_b["選手名"] == b_name].iloc[0]
            if is_add_mode:
                def_g, def_ab, def_h, def_2b, def_3b, def_hr, def_rbi, def_sb, def_bb, def_sf = 1, 4, 1, 0, 0, 0, 0, 0, 0, 0
            else:
                def_g = int(existing_row["試合"])
                def_ab = int(existing_row["打数"])
                def_h = int(existing_row["安打"])
                def_2b = int(existing_row["二塁打"])
                def_3b = int(existing_row["三塁打"])
                def_hr = int(existing_row["本塁打"])
                def_rbi = int(existing_row["打点"])
                def_sb = int(existing_row.get("盗塁", 0))
                def_bb = int(existing_row["四死球"])
                def_sf = int(existing_row["犠飛"])

        label_prefix = "【今回の試合分】" if is_add_mode else "【通算】"
        b_games = st.number_input(f"{label_prefix} 試合数", min_value=1, value=def_g)
        at_bats = st.number_input(f"{label_prefix} 打数", min_value=0, value=def_ab)
        hits = st.number_input(f"{label_prefix} 安打数（ヒット全体）", min_value=0, value=def_h)
        doubles = st.number_input(f"{label_prefix} 二塁打", min_value=0, value=def_2b)
        triples = st.number_input(f"{label_prefix} 三塁打", min_value=0, value=def_3b)
        homers = st.number_input(f"{label_prefix} 本塁打", min_value=0, value=def_hr)
        rbi = st.number_input(f"{label_prefix} 打点", min_value=0, value=def_rbi)
        stolen_bases = st.number_input(f"{label_prefix} 盗塁", min_value=0, value=def_sb)
        walks = st.number_input(f"{label_prefix} 四死球", min_value=0, value=def_bb)
        sac_flies = st.number_input(f"{label_prefix} 犠飛", min_value=0, value=def_sf)

    with col_result:
        if is_add_mode and existing_row is not None:
            tot_g = int(existing_row["試合"]) + b_games
            tot_ab = int(existing_row["打数"]) + at_bats
            tot_h = int(existing_row["安打"]) + hits
            tot_2b = int(existing_row["二塁打"]) + doubles
            tot_3b = int(existing_row["三塁打"]) + triples
            tot_hr = int(existing_row["本塁打"]) + homers
            tot_rbi = int(existing_row["打点"]) + rbi
            tot_sb = int(existing_row.get("盗塁", 0)) + stolen_bases
            tot_bb = int(existing_row["四死球"]) + walks
            tot_sf = int(existing_row["犠飛"]) + sac_flies
            st.info(f"現在の登録通算（{int(existing_row['打数'])}打数 {int(existing_row['安打'])}安打 {int(existing_row.get('盗塁', 0))}盗塁 / 打率 {existing_row['打率']:.3f}）に今回の成績を加算します。")
        else:
            tot_g, tot_ab, tot_h, tot_2b, tot_3b, tot_hr, tot_rbi, tot_sb, tot_bb, tot_sf = (
                b_games, at_bats, hits, doubles, triples, homers, rbi, stolen_bases, walks, sac_flies
            )

        singles, avg, obp, slg, ops = calc_batting_metrics(tot_ab, tot_h, tot_2b, tot_3b, tot_hr, tot_bb, tot_sf)

        report_title = "加算後の最新シーズン通算" if (is_add_mode and existing_row is not None) else "打撃レポート"
        st.subheader(f"📊 {target_year}年：{b_name} の{report_title}")
        m1, m2, m3, m4, m5 = st.columns(5)
        m1.metric("打率", f"{avg:.3f}")
        m2.metric("出塁率", f"{obp:.3f}")
        m3.metric("長打率", f"{slg:.3f}")
        m4.metric("OPS", f"{ops:.3f}")
        m5.metric("盗塁", f"{tot_sb} 個")

        btn_label = f"➕ {target_year}年の成績に足し算してセーブ" if (is_add_mode and existing_row is not None) else f"💾 {target_year}年の打撃データをセーブ"
        if st.button(btn_label, type="primary"):
            df_b = load_batting()
            df_b = df_b[~((df_b["年度"] == target_year) & (df_b["選手名"] == b_name))]
            new_row = pd.DataFrame([{
                "年度": target_year, "選手名": b_name, "試合": tot_g, "打数": tot_ab, "安打": tot_h,
                "二塁打": tot_2b, "三塁打": tot_3b, "本塁打": tot_hr, "打点": tot_rbi,
                "盗塁": tot_sb, "四死球": tot_bb, "犠飛": tot_sf,
                "打率": avg, "出塁率": obp, "長打率": slg, "OPS": ops
            }])
            df_b = pd.concat([df_b, new_row], ignore_index=True)
            ok, msg = save_batting(df_b)
            st.success(f"{target_year}年の「{b_name}」を保存しました！（通算 {tot_ab}打数 {tot_h}安打 {tot_sb}盗塁 / 打率 {avg:.3f}）")
            if ok:
                st.caption(f"☁️ {msg}")
            else:
                st.warning(msg)

        st.subheader("通算安打の内訳グラフ")
        chart_data = pd.DataFrame({
            "種類": ["1.単打", "2.二塁打", "3.三塁打", "4.本塁打"],
            "本数": [singles, tot_2b, tot_3b, tot_hr]
        }).set_index("種類")
        st.bar_chart(chart_data)

# ==========================================
# 2. 投手入力・計算＆登録（累計加算・自動セーブ）
# ==========================================
elif page == "⚾ 投手入力・計算＆登録":
    st.title("⚾ チーム投手成績シミュレーター＆登録")
    df_p_existing = load_pitching()

    p_input_mode = st.radio(
        "入力モードを選択",
        ["➕ 今日の登板成績を足し算（累計加算）", "🔄 通算成績を上書き修正"],
        horizontal=True,
        key="p_mode"
    )
    p_is_add = (p_input_mode == "➕ 今日の登板成績を足し算（累計加算）")

    p_col_input, p_col_result = st.columns([1, 2])

    with p_col_input:
        p_target_year = st.selectbox("登録する年度", YEARS_LIST, key="p_year")
        df_year_p = df_p_existing[df_p_existing["年度"] == p_target_year] if not df_p_existing.empty else pd.DataFrame()
        existing_p_names = df_year_p["投手名"].tolist() if not df_year_p.empty else []

        p_select_mode = st.selectbox("投手を選択", ["➕ 新規投手を追加する"] + existing_p_names)
        existing_prow = None

        if p_select_mode == "➕ 新規投手を追加する":
            p_name = st.text_input("新しい投手名", "投手B")
            if p_is_add:
                def_pg, def_w, def_l, def_ip, def_er, def_ph, def_pbb, def_so = 1, 0, 0, 5.0, 1, 4, 1, 5
            else:
                def_pg, def_w, def_l, def_ip, def_er, def_ph, def_pbb, def_so = 10, 5, 2, 55.0, 14, 45, 15, 52
        else:
            p_name = p_select_mode
            existing_prow = df_year_p[df_year_p["投手名"] == p_name].iloc[0]
            if p_is_add:
                def_pg, def_w, def_l, def_ip, def_er, def_ph, def_pbb, def_so = 1, 0, 0, 5.0, 1, 4, 1, 5
            else:
                def_pg = int(existing_prow["登板"])
                def_w = int(existing_prow["勝利"])
                def_l = int(existing_prow["敗戦"])
                def_ip = float(existing_prow["投球回"])
                def_er = int(existing_prow["自責点"])
                def_ph = int(existing_prow["被安打"])
                def_pbb = int(existing_prow["与四球"])
                def_so = int(existing_prow["奪三振"])

        p_prefix = "【今回の登板分】" if p_is_add else "【通算】"
        p_games = st.number_input(f"{p_prefix} 登板数", min_value=1, value=def_pg)
        wins = st.number_input(f"{p_prefix} 勝利", min_value=0, value=def_w)
        losses = st.number_input(f"{p_prefix} 敗戦", min_value=0, value=def_l)
        innings = st.number_input(f"{p_prefix} 投球回（例：5.0 / 5.33）", min_value=0.0, value=def_ip, step=0.1)
        earned_runs = st.number_input(f"{p_prefix} 自責点", min_value=0, value=def_er)
        p_hits = st.number_input(f"{p_prefix} 被安打", min_value=0, value=def_ph)
        p_walks = st.number_input(f"{p_prefix} 与四球", min_value=0, value=def_pbb)
        strikeouts = st.number_input(f"{p_prefix} 奪三振", min_value=0, value=def_so)

    with p_col_result:
        if p_is_add and existing_prow is not None:
            tot_pg = int(existing_prow["登板"]) + p_games
            tot_w = int(existing_prow["勝利"]) + wins
            tot_l = int(existing_prow["敗戦"]) + losses
            tot_ip = round(float(existing_prow["投球回"]) + innings, 2)
            tot_er = int(existing_prow["自責点"]) + earned_runs
            tot_ph = int(existing_prow["被安打"]) + p_hits
            tot_pbb = int(existing_prow["与四球"]) + p_walks
            tot_so = int(existing_prow["奪三振"]) + strikeouts
            st.info(f"現在の登録通算（{existing_prow['投球回']}回 防御率 {existing_prow['防御率']:.2f}）に今回の登板成績を加算します。")
        else:
            tot_pg, tot_w, tot_l, tot_ip, tot_er, tot_ph, tot_pbb, tot_so = (
                p_games, wins, losses, innings, earned_runs, p_hits, p_walks, strikeouts
            )

        era, whip, k9, k_bb = calc_pitching_metrics(tot_ip, tot_er, tot_ph, tot_pbb, tot_so)

        p_report_title = "加算後の最新シーズン通算" if (p_is_add and existing_prow is not None) else "投手レポート"
        st.subheader(f"📊 {p_target_year}年：{p_name} の{p_report_title}")
        pm1, pm2, pm3, pm4 = st.columns(4)
        pm1.metric("防御率 (ERA)", f"{era:.2f}")
        pm2.metric("WHIP", f"{whip:.2f}")
        pm3.metric("奪三振率 (K/9)", f"{k9:.2f}")
        pm4.metric("K/BB", f"{k_bb:.2f}")

        p_btn_label = f"➕ {p_target_year}年の成績に足し算してセーブ" if (p_is_add and existing_prow is not None) else f"💾 {p_target_year}年の投手データをセーブ"
        if st.button(p_btn_label, type="primary"):
            df_p = load_pitching()
            df_p = df_p[~((df_p["年度"] == p_target_year) & (df_p["投手名"] == p_name))]
            new_p_row = pd.DataFrame([{
                "年度": p_target_year, "投手名": p_name, "登板": tot_pg, "勝利": tot_w, "敗戦": tot_l,
                "投球回": tot_ip, "自責点": tot_er, "被安打": tot_ph,
                "与四球": tot_pbb, "奪三振": tot_so,
                "防御率": era, "WHIP": whip, "奪三振率": k9, "K/BB": k_bb
            }])
            df_p = pd.concat([df_p, new_p_row], ignore_index=True)
            ok, msg = save_pitching(df_p)
            st.success(f"{p_target_year}年の「{p_name}」を保存しました！（通算 {tot_ip}回 / 防御率 {era:.2f}）")
            if ok:
                st.caption(f"☁️ {msg}")
            else:
                st.warning(msg)

# ==========================================
# 3. チーム成績ランキング一覧（盗塁ランキング対応）
# ==========================================
elif page == "📋 チーム成績ランキング一覧":
    st.title("📋 チーム成績一覧＆ランキング")

    top_c1, top_c2 = st.columns([1, 1])
    with top_c1:
        team_view = st.radio("表示する部門を選択", ["🏏 野手（打撃成績）", "⚾ 投手（投手成績）"], horizontal=True)
    with top_c2:
        filter_year = st.selectbox("表示する年度を選択", ["すべての年度"] + YEARS_LIST)

    if team_view == "🏏 野手（打撃成績）":
        df_b = load_batting()
        if filter_year != "すべての年度" and not df_b.empty:
            df_b_view = df_b[df_b["年度"] == filter_year]
        else:
            df_b_view = df_b

        if df_b_view.empty:
            st.info(f"「{filter_year}」の野手データはまだ登録されていません。")
        else:
            sort_b = st.selectbox("並べ替える指標", ["OPS", "打率", "本塁打", "打点", "盗塁", "安打", "出塁率", "長打率"])
            df_b_sorted = df_b_view.sort_values(by=sort_b, ascending=False).reset_index(drop=True)

            st.dataframe(
                df_b_sorted.style.format({"打率": "{:.3f}", "出塁率": "{:.3f}", "長打率": "{:.3f}", "OPS": "{:.3f}"}),
                use_container_width=True
            )

            col_g1, col_g2 = st.columns([2, 1])
            with col_g1:
                st.subheader(f"📊 選手別「{sort_b}」比較グラフ")
                chart_df = df_b_sorted.copy()
                if filter_year == "すべての年度":
                    chart_df["表示名"] = chart_df["年度"].astype(str) + "_" + chart_df["選手名"]
                else:
                    chart_df["表示名"] = chart_df["選手名"]
                st.bar_chart(chart_df[["表示名", sort_b]].set_index("表示名"))

            with col_g2:
                st.subheader("📥 バックアップ保存")
                csv_b = df_b_sorted.to_csv(index=False, encoding="utf-8-sig").encode("utf-8-sig")
                st.download_button("CSVをダウンロード", data=csv_b, file_name=f"team_batting_{filter_year}.csv", mime="text/csv")
                st.caption("※選手の削除や名前の書き換えは左メニュー「⚙️ 選手データの削除・名前変更」から行えます。")

    else:
        df_p = load_pitching()
        if filter_year != "すべての年度" and not df_p.empty:
            df_p_view = df_p[df_p["年度"] == filter_year]
        else:
            df_p_view = df_p

        if df_p_view.empty:
            st.info(f"「{filter_year}」の投手データはまだ登録されていません。")
        else:
            sort_p = st.selectbox("並べ替える指標", ["防御率", "勝利", "奪三振", "WHIP", "奪三振率", "K/BB", "投球回"])
            asc_p = True if sort_p in ["防御率", "WHIP"] else False
            df_p_sorted = df_p_view.sort_values(by=sort_p, ascending=asc_p).reset_index(drop=True)

            st.dataframe(
                df_p_sorted.style.format({"投球回": "{:.1f}", "防御率": "{:.2f}", "WHIP": "{:.2f}", "奪三振率": "{:.2f}", "K/BB": "{:.2f}"}),
                use_container_width=True
            )

            col_pg1, col_pg2 = st.columns([2, 1])
            with col_pg1:
                st.subheader(f"📊 投手別「{sort_p}」比較グラフ")
                chart_pdf = df_p_sorted.copy()
                if filter_year == "すべての年度":
                    chart_pdf["表示名"] = chart_pdf["年度"].astype(str) + "_" + chart_pdf["投手名"]
                else:
                    chart_pdf["表示名"] = chart_pdf["投手名"]
                st.bar_chart(chart_pdf[["表示名", sort_p]].set_index("表示名"))

            with col_pg2:
                st.subheader("📥 バックアップ保存")
                csv_p = df_p_sorted.to_csv(index=False, encoding="utf-8-sig").encode("utf-8-sig")
                st.download_button("CSVをダウンロード", data=csv_p, file_name=f"team_pitching_{filter_year}.csv", mime="text/csv")
                st.caption("※投手の削除や名前の書き換えは左メニュー「⚙️ 選手データの削除・名前変更」から行えます。")

# ==========================================
# 4. 選手データの削除・名前変更（自動セーブ対応）
# ==========================================
elif page == "⚙️ 選手データの削除・名前変更":
    st.title("⚙️ 選手データの削除・名前変更")
    manage_type = st.radio("管理するデータを選択", ["🏏 野手データ（打撃）", "⚾ 投手データ（投手）"], horizontal=True)

    if manage_type == "🏏 野手データ（打撃）":
        df_b = load_batting()
        if df_b.empty:
            st.info("登録されている野手データはありません。")
        else:
            st.subheader("現在の登録データ一覧")
            st.dataframe(df_b[["年度", "選手名", "試合", "打数", "安打", "本塁打", "打点", "盗塁", "打率", "OPS"]], use_container_width=True, hide_index=True)

            df_b = df_b.reset_index(drop=True)
            options = [f"{int(row['年度'])}年 : {row['選手名']}" for _, row in df_b.iterrows()]
            selected_idx = st.selectbox("操作したい選手を選んでください", range(len(options)), format_func=lambda i: options[i])

            target_row = df_b.iloc[selected_idx]
            sel_year = int(target_row["年度"])
            sel_name = target_row["選手名"]

            col_rename, col_delete = st.columns(2)

            with col_rename:
                with st.container(border=True):
                    st.markdown("#### ✏️ 選手名を変更する")
                    new_name = st.text_input("新しい選手名を入力", value=sel_name)
                    if st.button("名前を変更してセーブ", type="primary"):
                        if new_name.strip():
                            df_b.at[selected_idx, "選手名"] = new_name.strip()
                            save_batting(df_b)
                            st.success(f"「{sel_name}」を「{new_name.strip()}」に変更しました！")
                            st.rerun()

            with col_delete:
                with st.container(border=True):
                    st.markdown("#### 🗑️ この選手データを削除する")
                    st.write(f"対象：**{sel_year}年 {sel_name}**（{int(target_row['打数'])}打数 {int(target_row['安打'])}安打）")
                    if st.button("このデータを削除してセーブ"):
                        df_b = df_b.drop(index=selected_idx).reset_index(drop=True)
                        save_batting(df_b)
                        st.warning(f"「{sel_year}年 {sel_name}」を削除しました。")
                        st.rerun()

    else:
        df_p = load_pitching()
        if df_p.empty:
            st.info("登録されている投手データはありません。")
        else:
            st.subheader("現在の登録データ一覧")
            st.dataframe(df_p[["年度", "投手名", "登板", "勝利", "敗戦", "投球回", "奪三振", "防御率"]], use_container_width=True, hide_index=True)

            df_p = df_p.reset_index(drop=True)
            p_options = [f"{int(row['年度'])}年 : {row['投手名']}" for _, row in df_p.iterrows()]
            p_selected_idx = st.selectbox("操作したい投手を選んでください", range(len(p_options)), format_func=lambda i: p_options[i])

            p_target_row = df_p.iloc[p_selected_idx]
            p_sel_year = int(p_target_row["年度"])
            p_sel_name = p_target_row["投手名"]

            col_prename, col_pdelete = st.columns(2)

            with col_prename:
                with st.container(border=True):
                    st.markdown("#### ✏️ 投手名を変更する")
                    p_new_name = st.text_input("新しい投手名を入力", value=p_sel_name)
                    if st.button("名前を変更してセーブ", type="primary"):
                        if p_new_name.strip():
                            df_p.at[p_selected_idx, "投手名"] = p_new_name.strip()
                            save_pitching(df_p)
                            st.success(f"「{p_sel_name}」を「{p_new_name.strip()}」に変更しました！")
                            st.rerun()

            with col_pdelete:
                with st.container(border=True):
                    st.markdown("#### 🗑️ この投手データを削除する")
                    st.write(f"対象：**{p_sel_year}年 {p_sel_name}**（{p_target_row['投球回']}回 防御率{p_target_row['防御率']:.2f}）")
                    if st.button("このデータを削除してセーブ"):
                        df_p = df_p.drop(index=p_selected_idx).reset_index(drop=True)
                        save_pitching(df_p)
                        st.warning(f"「{p_sel_year}年 {p_sel_name}」を削除しました。")
                        st.rerun()

# ==========================================
# 5. MLB選手分析
# ==========================================
elif page == "🌎 MLB選手分析":
    st.title("🌎 MLB選手分析ダッシュボード")

    search_c1, search_c2, search_c3 = st.columns([2, 1, 1])
    with search_c1:
        selected_player_label = st.selectbox("選手を選択してください", list(MLB_PLAYERS.keys()))
    with search_c2:
        target_season = st.selectbox("対象シーズン", YEARS_LIST)
    with search_c3:
        role_mode = st.radio("表示モード", ["🏏 打者", "⚾ 投手"], horizontal=True)

    player = None
    try:
        player_id = MLB_PLAYERS[selected_player_label]
        if player_id is not None:
            player = get_mlb_player_by_id(player_id)
        else:
            custom_query = st.text_input("検索したい選手名（英語表記）を入力", "Mookie Betts")
            if custom_query:
                people = search_mlb_player(custom_query)
                if people:
                    opts = {f"{p['fullName']} ({p.get('currentTeam', {}).get('name', 'FA')})": p for p in people}
                    picked = st.selectbox("検索結果から選択", list(opts.keys()))
                    player = opts[picked]
                else:
                    st.warning("該当する選手が見つかりませんでした。")

        if player:
            group_key = "hitting" if role_mode == "🏏 打者" else "pitching"
            season_rows = []
            target_stat_dict = {}

            for stat_block in player.get("stats", []):
                if stat_block.get("group", {}).get("displayName") == group_key:
                    for sp in stat_block.get("splits", []):
                        yr = sp.get("season")
                        s = sp.get("stat", {})
                        if group_key == "hitting":
                            season_rows.append({
                                "年度": yr,
                                "打席": s.get("plateAppearances", 0),
                                "打数": s.get("atBats", 0),
                                "得点": s.get("runs", 0),
                                "安打": s.get("hits", 0),
                                "本塁打": s.get("homeRuns", 0),
                                "盗塁": s.get("stolenBases", 0),
                                "打率": s.get("avg", ".000"),
                                "出塁率": s.get("obp", ".000"),
                                "長打率": s.get("slg", ".000"),
                                "OPS": s.get("ops", ".000")
                            })
                        else:
                            season_rows.append({
                                "年度": yr,
                                "登板": s.get("gamesPlayed", 0),
                                "勝利": s.get("wins", 0),
                                "敗戦": s.get("losses", 0),
                                "投球回": s.get("inningsPitched", "0.0"),
                                "奪三振": s.get("strikeOuts", 0),
                                "防御率": s.get("era", "0.00"),
                                "WHIP": s.get("whip", "0.00")
                            })
                        if str(yr) == str(target_season):
                            target_stat_dict = s

            col_profile, col_pct = st.columns([1.3, 1.2])

            with col_profile:
                st.subheader(player["fullName"])
                pos = player.get("primaryPosition", {}).get("abbreviation", "-")
                team_name = player.get("currentTeam", {}).get("name", "-")
                st.markdown(f"**ポジション: {pos} ｜ 所属: {team_name}**")
                if season_rows:
                    df_seasons = pd.DataFrame(season_rows).drop_duplicates(subset=["年度"]).sort_values("年度")
                    st.dataframe(df_seasons, use_container_width=True, hide_index=True)
                else:
                    st.info("選択した部門（打者/投手）の年度別データがありません。")

            with col_pct:
                st.subheader(f"{target_season}年 リーグ内順位指標 (1〜99)")
                if not target_stat_dict:
                    st.warning(f"{target_season}年の出場データがありません。")
                else:
                    df_league = get_league_distribution(target_season, group=group_key)
                    if role_mode == "🏏 打者":
                        metrics_def = [
                            ("1. OPS", "ops", True),
                            ("2. 長打率", "slg", True),
                            ("3. 出塁率", "obp", True),
                            ("4. 打率", "avg", True),
                            ("5. 本塁打", "homeRuns", True),
                            ("6. 打点", "rbi", True),
                            ("7. 盗塁", "stolenBases", True),
                            ("8. 四球", "baseOnBalls", True),
                            ("9. 三振少なさ", "strikeOuts", False)
                        ]
                    else:
                        metrics_def = [
                            ("1. 防御率", "era", False),
                            ("2. WHIP", "whip", False),
                            ("3. 奪三振", "strikeOuts", True),
                            ("4. 被打率", "avg", False),
                            ("5. 勝利数", "wins", True),
                            ("6. 与四球少なさ", "baseOnBalls", False)
                        ]

                    pct_rows = []
                    for label, api_key, higher_good in metrics_def:
                        val_raw = target_stat_dict.get(api_key)
                        if val_raw is not None and api_key in df_league.columns:
                            pct = calc_percentile(df_league[api_key], float(val_raw), higher_is_better=higher_good)
                            pct_rows.append({"指標": label, "パーセンタイル": pct, "実数値": str(val_raw)})

                    if pct_rows:
                        df_pct = pd.DataFrame(pct_rows)
                        st.bar_chart(df_pct.set_index("指標")["パーセンタイル"], horizontal=True)
                        st.dataframe(df_pct, use_container_width=True, hide_index=True)

    except Exception as e:
        st.error(f"MLBデータの取得中にエラーが発生しました: {e}")
