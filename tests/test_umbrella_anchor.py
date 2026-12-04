"""總錨（failure log #190，2026-12-04；使用者「開發ok」）。

守三件事：
1. `demand_chain`：具體錨優先（任何距離）、找具體錨時不穿過總錨往上走；走不到任何具體錨才落到總錨；
   沒有總錨時與 2026-12-04 之前同一條鏈（同一個 BFS）。
2. `umbrella_cover`：序列非空且全部落在總錨序列裡的錨才算被涵蓋；沒有序列的錨（DRAM）不算；總錨沒有序列就什麼都不涵蓋。
3. 出貨的設定：總錨在白名單裡、AI 算力叢集建置是總錨、涵蓋 AI 交換器與 HBM、不涵蓋 DRAM。
"""
from __future__ import annotations

from alpha.demand_anchor import umbrella_cover
from alpha.providers.demand_anchor import load_config
from query.bottleneck import demand_chain, load_demand_anchors, load_umbrella_anchors

U, S, S2 = "tech:umbrella", "tech:specific", "tech:zz_specific"
T, X = "tech:target", "tech:middle"


def test_a_reversed_edge_above_the_umbrella_no_longer_relabels_the_row() -> None:
    # 本圖 `A enables B` ＝ B 被 A 需要：upward[B] ∋ A。U enables T（對）、S enables U（方向寫反）→ upward[U] ∋ S
    upward = {T: {U}, U: {S}}
    assert demand_chain(T, upward, anchors={S}, umbrella=()) == [S, U, T]         # 舊行為（U 不在白名單）：穿過 U 走到 S
    assert demand_chain(T, upward, anchors={U, S}, umbrella={U}) == [U, T]        # 總錨：不往它上面走


def test_a_specific_anchor_at_any_depth_beats_the_umbrella() -> None:
    upward = {T: {U, X}, X: {S}}
    assert demand_chain(T, upward, anchors={U, S}, umbrella={U}) == [S, X, T]
    # 同距離時不再照字母序：S2 字母序在 U 後面，仍是具體錨先
    assert demand_chain(T, {T: {U, S2}}, anchors={U, S2}, umbrella={U}) == [S2, T]


def test_the_umbrella_is_the_last_resort_and_itself_is_its_own_anchor() -> None:
    assert demand_chain(T, {T: {X}, X: {U}}, anchors={U, S}, umbrella={U}) == [U, X, T]
    assert demand_chain(U, {U: {S}}, anchors={U, S}, umbrella={U}) == [U]
    assert demand_chain(T, {T: {X}}, anchors={U, S}, umbrella={U}) is None       # 走不到就是走不到
    # 不在白名單裡的總錨不算數
    assert demand_chain(T, {T: {U}, U: {S}}, anchors={S}, umbrella={U}) == [S, U, T]


def test_umbrella_cover_is_mechanical_from_the_series() -> None:
    config = {"anchors": {U: ["a", "b"], S: ["a", "b"], S2: ["a"], "tech:wide": ["a", "c"], "tech:none": []}}
    assert umbrella_cover([U], config) == {S: [U], S2: [U]}
    assert umbrella_cover(["tech:none"], config) == {}                           # 總錨沒序列＝不猜


def test_the_shipped_config_makes_ai_compute_buildout_the_umbrella_over_ai_series_only() -> None:
    umbrellas = load_umbrella_anchors()
    assert "tech:ai_compute_buildout" in umbrellas and umbrellas <= load_demand_anchors()
    cover = umbrella_cover(umbrellas, load_config())
    assert cover["tech:ai_switch"] == ["tech:ai_compute_buildout"] and cover["tech:hbm"] == ["tech:ai_compute_buildout"]
    assert "tech:dram_technology" not in cover                                    # 需求不只 AI 資本支出的錨不硬掛
