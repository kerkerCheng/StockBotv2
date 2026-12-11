# 題材掃描 — 2026-12-12

- 窗：2026-12-04（上一份 `theme_scan_2026-12-04.md`）～2026-12-12，8 天。範圍是 `config/themes.txt` 的 6 組（cpo、sivers、robotics、power、cooling、aibio），另加「題材外的集中需求」（outside）。
- 搜尋：WebSearch 11 次（aibio 3、outside 2、power 2、robotics 1、sivers 1、cpo 1、cooling 1）。搜尋結果幾乎都沒有 12 月的日期，最新的多半是 2026 年 8–11 月的報導；下面每一條都標了「日期未核」或報導月份。
- 邊界（`skills/theme-scan`）：只發現、不處置。沒有追源、抽取、入圖，也沒有對任何 pq2 編號給 go／drop。觸發：使用者 2026-12-12 凌晨「1 2 3 4」裡的第 4 項（心跳提醒已 8 天沒掃題材，門檻 7 天）。
- **daily 這段時間的覆蓋**（lead 池 `first_seen` 落在窗內的 627 則）：X 362、EDGAR 90、MOPS 59、點名 49、外部雷達 33（題材外 22、cpo 5、cooling 3、robotics 2、power 2、outside 1，**aibio 0、sivers 0**）、拆層研究題 32。aibio 的外部雷達連三輪是 0，所以這輪的搜尋先放 aibio。
- Stage 0：`python -m engine_b.cli onboard-candidates` 共 150 個（lead 逐字點名、名冊沒有）；12-04 之後第一次被點名的 8 個：CCML、CDW、FCEL、GLXY、HNHPF、MCHP、PLUG、SNX。全是大型股，或是總經、券商貼文順帶點名的；CCML 是 MLCC，那一層使用者 12-10 已說不拆。**沒有 onboard 提名。**

## 30 秒 brief

- **aibio：虛擬細胞模型的擾動資料量落在誰身上**。Arc 2026 虛擬細胞挑戰用 10x Flex 單細胞試劑加 Ultima UG100 定序做六株細胞；Tahoe、Arc、Biohub 合做 1.2 億細胞的開源資料集；Illumina 推十億細胞圖譜與 CellularAI 模型。三問都中：付錢的是 AI 模型計畫、買的是定序與單細胞試劑、落得到具名供應商。池子 0 則、圖上沒有這一層。→ research（已登 lead）
- **outside：類比與功率半導體漲價延到 2027**。Microchip 執行長預期晶圓代工與封裝明年一月再漲；一家台灣類比廠八成產品交期超過 16 週；Infineon 7 月把 AI 伺服器功率元件調漲一到兩成（都是 TrendForce 轉述）。供應商多、不是薄的一層；池子裡另有 TrendForce「四種關鍵晶片元件交期緩和」的反方線索。→ FYI
- 其餘：電力的渦輪機與變壓器交期、人形機器人的諧波減速機、液冷快接頭、CPO 的雷射與光纖、Sivers 的 Jabil beta——圖上都有那一層，或 daily 已經抓到。窗內沒有 daily 範圍外的新結構事件。
- 本輪沒有新需求錨，也沒有 onboard 提名。

## Topic Digest

### 1. 虛擬細胞模型的擾動資料量（aibio）→ research

- **摘要**：
  - Arc Institute 2026 虛擬細胞挑戰：在六株細胞上用 CRISPRi 做 Perturb-seq，用 10x Flex 做單細胞、Ultima UG100 定序；由 NVIDIA、10x Genomics、Ultima Genomics 贊助；今年是零樣本題、不給訓練集（Arc 公告，日期未核）。
  - 10x 自己的說法：Flex 在大規模時成本降四倍、每顆細胞測到的基因多五成（供應商自述）。
  - Tahoe Therapeutics、Arc、Biohub 合做 1.2 億顆細胞、22.5 萬組擾動的資料集，開源釋出，三方各承諾數百萬美元（GEN Edge 轉述，日期未核）。
  - Xaira 釋出自稱最大的公開 Perturb-seq 資料集，用的是自家的固定細胞平台——這是自製，不買外部試劑（反方線索）。
  - Illumina：十億細胞圖譜（2026-01 宣布）、CellularAI 模型（2026-11-19）。
- **來源**：
  - https://arcinstitute.org/news/virtual-cell-challenge-2026 （已登記成 lead）
  - https://arcinstitute.org/news/behind-the-data-virtual-cell-challenge
  - https://www.genengnews.com/gen-edge/tahoe-arc-institute-and-biohub-join-forces-on-massive-virtual-cell-dataset/
  - https://www.genengnews.com/topics/artificial-intelligence/xaira-therapeutics-releases-largest-perturb-seq-dataset-to-power-the-virtual-cell/
  - https://www.illumina.com/science/genomics-research/articles/introducing-the-cellularai-algorithm--predicting-single-cell-res.html
  - https://www.10xgenomics.com/peer-perspectives/arcinstitute
- **影響**：圖上沒有任何 aibio 的層節點（定序、單細胞、基因合成都查過 id）。池子裡 Perturb-seq 只有一則無關的（PerturbAI 與 OpenAI 的推理代理，10-21 判不研究），Tahoe、Xaira 0 則；10-07 aibio 拆解題裡查到的幾則都在基因合成、蛋白表達與驗證那一側。
- **為何值得研究**：虛擬細胞模型要的訓練資料是一顆顆細胞的擾動讀數，量跟著模型規模走；單細胞試劑與高通量定序的供給側家數不多。要回答的是：這些資料量占 10x Genomics、Ultima、Illumina 營收多少（若只是零頭就不是集中需求）、高通量單細胞試劑是不是只有一兩家能供、Xaira 這種自製會不會擴散。第一步是讀 10x 的 10-K 或季報，看擾動與 AI 客戶有沒有單獨寫出。

### 2. 類比與功率半導體漲價延到 2027（outside）→ FYI

- **摘要**（全部是 TrendForce 轉述 EE Times China、日經等，不是公司申報）：
  - 2026-11 底：類比 IC 的漲價壓力延到 2027；Microchip 執行長預期主要代工與封裝廠 2027 年 1 月再漲，Microchip 暫時自己吸收。
  - 一家台灣類比廠：八成產品交期超過 16 週，一年前是兩成五。
  - STMicro 2026 年漲三次；8 月功率元件交期一般 30 週以上、部分 52 週。Infineon 7 月把 AI 伺服器與車用功率元件調漲一到兩成。ADI 9 月第二次全面調價，TI 7 月調價。中國的聖邦、士蘭微也漲。
- **來源**：
  - https://www.trendforce.com/news/2026/08/21/news-stmicroelectronics-plans-third-2026-price-hike-for-august-23-power-device-lead-times-reportedly-hit-52-weeks/
  - https://www.trendforce.com/news/2026/08/13/news-adi-reportedly-set-to-raise-prices-again-on-september-with-military-chips-facing-up-to-30-hike/
  - https://www.trendforce.com/news/?p=67006 （2026-11 底，類比漲價延到 2027）
- **影響**：池子裡 Microchip 只有一則 11-07 的舊貼文；12-07 那則 TrendForce「四種關鍵晶片元件交期緩和」（`lead_39abfedb`，停放）是反方。
- **為何只是 FYI**：漲價跨類比、功率、MCU、射頻，賣方是一大群成熟製程廠，不是某個集中需求灌進一層薄的供應商。跟 AI 直接相關的那一段（AI 伺服器電源）已在 power 主題與 800VDC 拆層研究題裡。

### 3. 電力：渦輪機與變壓器交期（power）→ FYI

- 升壓變壓器交期 2026 年第一季超過 160 週（2024 年平均 143 週）；NERC 說大型電力變壓器最長 210 週；Siemens Energy 說美國燃氣渦輪訂單六成以上綁 AI 資料中心；行動式渦輪等到 2030 年代（多為 2026 年中的報導）。
- 圖上已有變壓器與上游各層；Bloom 氧化鈧的供給已有拆層題（`lead_1aca73aa`，停放）。這輪沒有 daily 範圍外的新事實。
- 來源：https://www.tomshardware.com/tech-industry/turbine-shortage-threatens-ai-datacenters-as-wait-times-stretch-into-2030 、https://www.powermag.com/cracking-the-power-supply-chain-code/ 、https://nasdaq.com/articles/prediction-bloom-energys-backlog-will-top-50-billion-years-end

### 4. 人形機器人：諧波減速機產能（robotics）→ FYI

- 綠的諧波（Leaderdrive）據報產能已到 100 萬台、年底要到 150 萬台（36Kr，公司口徑，日期未核）；券商估每台人形機器人目前約 14 個諧波減速機、之後超過 20 個；一份 Substack 估 2028 年基本情境需求是現有全球產能的三倍（單一作者）。
- 圖上已有 `tech:strain_wave_gear`、`tech:rv_reducer`，Leaderdrive 已在圖上。若要用，是那一層讀圖的供給時鐘，要先找到綠的自己的公告。
- 來源：https://eu.36kr.com/en/p/3968463666098691 、https://www.mckinsey.com/industries/industrials/our-insights/turning-humanoid-supply-chain-constraints-into-billion-dollar-wins 、https://humanoidalpha.substack.com/p/harmonic-drive-systems-the-reducer

### 5. 液冷快接頭（cooling）→ FYI

- 一份研究報告（Energy Solutions，資料到 2026-10-30，來源品質未核）說 OCP 通用快接頭的供給八成以上在 CPC（Dover）、Stäubli、Parker、Danfoss 四家；SC26（2026-11-18）座談說液冷供應鏈壓力在升高，沒有數字。
- 圖上已有 `tech:liquid_cooling_quick_disconnect`；daily 窗內抓到富世達增產、奇鋐與雙鴻 11 月營收新高。
- 來源：https://energy-solutions.co/supply-chain/ai-data-centers/data-center-liquid-cooling-cdu-heat-exchanger-coupling-supply 、https://siliconangle.com/?p=854878

### 6. CPO 與 Sivers（cpo、sivers）→ FYI

- Sivers：與 Jabil 的 1.6T 光模組 beta 照計畫 2026 年 12 月做、客戶認證 2027 年第一季開始；第三季營收 3,080 萬瑞典克朗、年減 67%，重申第四季是營收轉折——daily 11-30 已抓到五則（X），都停放了。
- CPO：Lumentum 執行長說磷化銦缺口約三成、會比記憶體更嚴重；Corning 在 NVIDIA 多年合約下把美國產能擴十倍——池子都有。
- 來源：https://www.boerse-global.de/sivers-semiconductors-aktie-beta-muster-fertigung-haelt-den-zeitplan/848230 、https://www.tomshardware.com/tech-industry/semiconductors/lumentum-ceo-says-the-indium-phosphide-shortage-will-become-worse-than-memory

### 7. 基因合成的反方線索（aibio）→ FYI

- Twist 把 Gene Pools 包裝成 AI 用的產品（5 萬片段 10 個工作天出貨；零嵌合是公司自述）。
- 反方：*Science Advances* 2026-05 的 OMEGA 方法用一般實驗室技術平行組裝數百到數千個全長基因，每個基因成本最低 1.5 美元——命中 aibio 的反證關鍵字「gene synthesis price decline」「in-house wet lab」。
- 10-07 aibio 拆解的基因合成題（Twist、GenScript）都停放著，圖上沒有這一層；這一條只記在這裡，等那一題重開時一起讀。
- 來源：https://www.twistbioscience.com/blog/perspectives/Gene-Pools-AI 、https://scholars.duke.edu/publication/1823728

### 8. MLCC（outside）→ FYI，不重提

- Murata 4 月調漲 15–35%、國巨 7 月、三星電機中國出貨漲三成、太陽誘電 9 月第二次漲；TrendForce 看高階 MLCC 缺到 2027 上半年。池子已有 35 則。
- 使用者 2026-12-10 已說這一層**不拆**（大型在位者，拆了也只會是巨頭；`python -m engine_b.missing_layers list`）。這輪不重提。

## 建議 onboard 候選

無。12-04 之後第一次被點名的 8 個都是大型股或順帶點名（見開頭 Stage 0）。

## 新錨提案

無。

## 本次註冊的 lead

- `lead_de0bd2c42c067edd1ee7722c43650421`（`theme_scan:aibio`）：虛擬細胞模型的 Perturb-seq 資料量落在誰身上（10x Genomics、Ultima、Illumina）。

## 這份報告回答不了的

- 搜尋結果幾乎沒有 12 月的日期，「窗內沒有新事件」有一部分是搜尋引擎的新鮮度不夠，不全是「沒發生」。
- aibio 的外部雷達連三輪 0 則，是雷達沒蓋到，不是沒有事：這輪兩條 aibio 線索（第 1、7 條）全是手動搜尋找到的，而 Perturb-seq、Tahoe、Ultima Genomics 本來就在 aibio 的關鍵字裡。
