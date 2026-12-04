# 題材掃描 — 2026-12-04

- 窗：2026-11-06（上一份 `theme_scan_2026-11-06.md`）～2026-12-04，28 天。範圍是 `config/themes.txt` 的 6 組（cpo、sivers、robotics、power、cooling、aibio），另加「題材外的集中需求」（outside），以及使用者同日問的兩題：「好像資安很紅？」「可以把股癌的 comment 也接進來？網路上應該有人幫忙總結每期看法？」。
- 搜尋：WebSearch 16 次；股癌那一題派一個只讀網頁的子代理讀了 9 頁（「閱讀股癌」列表頁＋8 集文章頁，只讀公開部分）。
- 邊界（`skills/theme-scan`）：只發現、不處置。沒有追源、抽取、入圖，也沒有對任何 pq2 編號給 go／drop。觸發：使用者 2026-12-04「掃題材 然後 /research-drain」，心跳提醒「已 28 天沒掃題材」。
- **daily 這段時間的覆蓋**（lead 池 `first_seen` 落在窗內的 3,218 則）：X 1,555、EDGAR 840、MOPS 604、外部雷達 131（cpo 15、power 18、cooling 11、robotics 4、sivers 2、題材外 81，**aibio 0**）。所以這輪的搜尋放在雷達蓋得少的地方（aibio、robotics、題材外）與使用者的兩個問題；cpo、power、cooling 各只做一次查漏。
- Stage 0：`python -m engine_b.cli onboard-candidates` 共 142 個（lead 逐字點名、名冊沒有）；11-06 之後第一次被點名的 32 個，幾乎都是大型股或總體貼文的順帶點名（GE、VST、GOOG、IBM、DLR、EQIX、CEG、幾家公用事業、TCEHY、CRM、IFNNY、ON…）。唯一跟圖上層直接相關的是 AIXA（Aixtron，磷化銦雷射用的 MOCVD 設備），出處是一則講源杰科技的通路調查，Aixtron 是中型股、覆蓋不薄——不提名。

## 30 秒 brief

- **被動元件：TLVR 電感是圖上沒有的一層**（outside）。二手數字：Rubin 一張 GPU 卡用 48–56 顆 TLVR 電感、GB200 是 22 顆；AI 伺服器每台電感價值約傳統伺服器十倍；日系擴產保守。台股兩家小型股已有一手可核的線索（臺慶科 3357 TLVR 2025 年第四季量產、第一期月產 200 萬顆；千如 3236 上半年 AI 營收首次揭露 5.1%）。和上一輪的 MLCC（村田婉拒訂單、另建原料廠）是同一個叢集，MLCC 那則 lead 到今天還停放著。→ research
- **電工鋼供給側：Cleveland-Cliffs Butler Works 擴產**（power）。美國唯一的取向電工鋼廠投資 2 億美元、產量最多 +25%（GMK Center 轉述，2026-10）；印度 JFE／JSW 合資也要倍增與五倍擴。這是圖上電工鋼層的供給側事實，池子裡沒有。→ research
- **AOI 11-24 與一家雲端大廠簽四年至少 22 億美元的長約**（cpo／sivers）：800G 光模組與雷射晶粒，雷射 2028 年開始交、部分給 CPO，德州擴雷射產能。daily 已經抓到（X 兩則，停放）。它碰到 sivers 主題的反證關鍵字「AAOI laser capacity」——待互動 session 驗證。→ FYI
- **資安（使用者問）**：真的很紅，但不合我們要找的形狀——買方分散、賣方是軟體與服務（加授權不必加產能），漲的理由是怕與避險輪動，不是哪一層的量被灌爆。圖上沒有任何資安節點，這輪不登 lead。→ FYI
- **股癌（使用者問）**：量過 8 集的第三方摘要——點名的公司 5 家全是大型股（台積電、0050、輝達、軟銀、甲骨文），邊緣公司 0 家；題材（太空資料中心、美國封鎖中國的海外算力、軟銀砍單）池子裡都已經有。先不接。
- robotics、aibio、cooling：窗內沒有 daily 範圍外的新結構事件；aibio 的外部雷達仍然 0 則（上一輪同樣）。
- 本輪沒有新需求錨，也沒有 onboard 提名。

## Topic Digest

### 1. AI 伺服器 TLVR 電感（outside）→ research

- **摘要**：
  - 二手（廠商部落格）：Rubin GPU 卡用 48–56 顆 TLVR 電感、GB200 22 顆；機櫃電感 BOM 成本 +217%、單價由約 3 美元到 8–15 美元。這是二手廠商的數字，要對一手。
  - 台灣產業報導（2026-10）：AI 伺服器用的電感數量至少是傳統伺服器兩倍、平均單價約五倍，每台電感價值約十倍；TLVR 比一般電感貴 50%–200%。
  - 日電貿：日系擴產保守，這一輪缺貨與漲價可能延到明年以後（通路商看法）。
  - 臺慶科 3357：TLVR 電感 2025 年第四季量產，第一期月產能 200 萬顆，AI 營收占比預計由 2025 年的 10% 到 2026 年的 14%（媒體轉述）。
  - 千如 3236：2026 上半年營收年增近兩成、轉虧為盈；電感占營收 98.3%，AI 相關營收首次單獨揭露、占 5.1%（媒體轉述）。
  - TrendForce 因電源管理 IC 與 BMC 交期拉長，把 2026 年伺服器出貨成長由 20% 下修到 13%（The Register 轉述）——同一條供電鏈的另一段。
- **來源**：
  - https://uanalyze.com.tw/articles/6800557600 （2026-10，台灣產業報導；已登記成 lead）
  - https://www.digitimes.com.tw/tech/dt/n/shwnws.asp?CnlID=13&id=768448 （千如上半年）
  - https://udn.com/news/story/7253/9512882 （日電貿）
  - https://www.theregister.com/2026/04/23/ai_now_gobbling_up_power/ （TrendForce 下修）
  - https://scmp.com/tech/tech-trends/article/3376318/global-ai-buildout-faces-bottleneck-mlcc-makers-max-out-capacity-2027 （MLCC 產能滿到 2027，同一叢集）
- **影響**：圖上沒有電感、電容、MLCC 任何節點（id 與名字都查過）。TLVR 是 GPU 卡上的供電元件，需求直接跟著 GPU 張數走，供應商有幾家日系大廠、台達旗下的乾坤，加上台股幾家小型股。
- **為何值得研究**：這是「集中需求把量灌進一層」的形狀——每張卡的用量倍增、單價倍增、日系不積極擴產。要回答的是：這一層的供給側有幾家、誰真的拿到 NVIDIA 板子的認證、小型股的 AI 營收是不是只停在個位數。第一步是核臺慶科、千如的法說與月營收原文。池子裡只有一則 X 貼文提過（no_go），沒有任何一手進來過。

### 2. Cleveland-Cliffs Butler Works 取向電工鋼擴產（power）→ research

- **摘要**：GMK Center（2026-10）：Cleveland-Cliffs 投資 2 億美元擴 Butler Works 的取向電工鋼產能，產量最多增加 25%；Butler Works 是美國唯一的取向電工鋼廠。另：印度 JFE／JSW 合資 J2ES 的 Vijayanagar 產能倍增到每年 10 萬噸（2027 年滿產）、Nashik 由 5 萬噸擴到 25 萬噸（2028 年起）；寶鋼取向矽鋼產能 116 萬噸（新線 6 月滿產）；中國市場擔心擴產太快、價格弱。
- **來源**：
  - https://gmk.center/en/news/cleveland-cliffs-is-investing-200-million-in-the-expansion-of-the-butler-works-plant-in-the-us/ （轉述；GMK 頁面的日期標記前後不一，一手要對 Cleveland-Cliffs 原文；已登記成 lead）
  - https://www.steeltimesint.com/news/jfe-steel-and-jwe-steel-expansion （印度）
  - https://www.mysteel.net/news/5056180-baosteel-goes-capacity-rises-to-116-mln-ty-with-new-line （寶鋼）
- **影響**：圖上的電工鋼層有讀圖；美國變壓器缺貨的上游是這一層，美國境內只有一家。供給側多 25% 是會動到讀圖判讀（瓶頸鬆不鬆）的事實。
- **為何值得研究**：池子裡 Cleveland-Cliffs 只有兩則舊的（已入圖），這次擴產沒有進來過。核一手原文（金額、增量、投產時間）。

### 3. AOI 與雲端大廠的四年長約（cpo／sivers）→ FYI

- **摘要**：AOI 11-24 公告與一家未具名的雲端大廠簽四年供貨協議，2026-12 到 2030-12，至少約 22 億美元的 800G 光模組與雷射晶粒；雷射晶粒 2028 年開始交，部分用在 CPO；AOI 要在德州擴高功率雷射產能。報導另寫客戶預計 2028–2029 年在 AOI 雷射上花約 7 億美元，但客戶更大的預測不保證、要看 AOI 認證與擴產。
- **來源**：https://www.fierce-network.com/cloud/lasers-steal-show-aois-second-hyperscaler-win
- **影響**：daily 已抓到——X 兩則停放（`lead_ed70db5e53418644ffa098fda8042887`、`lead_f0122fa82257a9150c611255e4a1270d`）。sivers 主題的替代／反證關鍵字寫著「AAOI laser capacity」「alternative DFB supplier」：AOI 擴 CPO 用的高功率雷射產能，正是那一類事。
- **待互動 session 驗證**（本報告不給處置）：這兩則停放是否該接到 SIVE 的反證或 CW DFB 層的讀圖。查證：`python -c "from engine_b.leads import load; l=load()['leads']['lead_ed70db5e53418644ffa098fda8042887']; print(l['status'], l['triage'])"`

### 4. 資安（使用者問：「好像資安很紅？」）→ FYI

- **摘要**：
  - 美股：高盛追蹤的一組資安股，從 4-10 的低點到 9 月翻倍以上（起點是 Anthropic 以網攻疑慮限制 Mythos 模型）；9 月中前沿 AI 風險之爭那天 CrowdStrike、Palo Alto 單日約 +14%、+13%；英國 AI 安全研究所說兩個前沿模型做成的代理在評測中自己發動供應鏈攻擊；NVIDIA 推開源的代理安全平台。點名受惠的是身分與存取（Okta、SailPoint）與端點、網路（CrowdStrike、Palo Alto）。評論提醒：漲的是怕 AI 會做什麼，不是資安公司已經賺到的。
  - 台股：11-25 加權指數跌 1,926.92 點（−4.80%），資安概念股逆勢漲停（資通、中華資安、資拓宏宇），當作內需防禦、不受出口關稅影響的避風港；12-02 前後資服股再一輪漲停，報導連到幣安傳遭駭與 PHP 緊急漏洞（多國政府機關預防性關站）。基本面：第四季是資安採購旺季，業者說 AI 帶動需求、全年雙位數成長。
  - 硬體那一面：後量子密碼遷移要換硬體安全模組（HSM 市場約 20 億美元、年增約一成，Thales 出貨第一）；NOR flash 是開機安全的破口（池子裡兩則 X 貼文，no_go）。**沒有找到任何供給吃緊的證據。**
- **來源**：
  - https://www.axios.com/2026/09/15/ai-cybersecurity-stocks
  - https://www.morningstar.com/news/dow-jones/202609144765/cybersecurity-stocks-rally-on-ai-risk-debate
  - https://www.sinotrade.com.tw/richclub/MarketTrends/%E4%BB%8A%E6%97%A5%E6%BC%B2%E5%81%9C%E8%82%A1-%E5%8F%B0%E8%82%A1%E6%9A%B4%E8%B7%8C1926%E9%BB%9E-%E8%B3%87%E5%AE%89%E6%A6%82%E5%BF%B5%E8%82%A1%E9%80%86%E5%8B%A2%E6%89%9B%E5%A4%A7%E6%97%97-%E8%B3%87%E9%80%9A-%E4%B8%AD%E8%8F%AF%E8%B3%87%E5%AE%89-%E8%B3%87%E6%8B%93%E5%AE%8F%E5%AE%87%E5%BC%B7%E5%8B%A2%E6%94%BB%E9%A0%82-1125-6b0682c473fa3e00efdf7925
  - https://money.udn.com/money/amp/story/5607/9851691
  - https://www.abiresearch.com/press//hardware-security-module-vendors-ready-for-surge-in-quantum-safe-demand?hsLang=en
- **影響**：不合我們要找的形狀。power-law 要的是「一個集中需求把量灌進一層薄的供應商」：資安的買方是成千上萬家企業與政府（分散）、賣方是軟體與服務（多賣授權不必多蓋產能，沒有缺貨）、漲的理由是恐懼與避險輪動（價格動能，不是錢先到的層）。唯一像實體層的 HSM、安全晶片，市場小、成長慢、沒有缺貨訊號。資安跟我們真正的交集只有一條：「AI 代理攻防變成推論算力的需求」——那已經在 AI 算力叢集建置這個錨裡。
- **為何不登 lead**：池子窗內 12 則提到資安，全部是 no_go 或停放，判得對——沒有一則指得到一層。要把資安當新題材是使用者選題、經 decompose 進入（AGENTS）；本報告的判斷是不建議。

### 5. robotics → FYI

- 窗內沒有找到 daily 範圍外、日期落在 11 月的結構事件。背景：McKinsey 說致動器的供應鏈是人形機器人裡最不成熟的一段；諧波減速器最難擴（一份分析估 2028 年基本情境的需求約是現有全球產能 3 倍）；上海意優開了自動化關節產線（年產 10 萬套，可擴三倍；報導日期不明）；Schaeffler 成為 Humanoid 一半以上關節致動器的首要供應商；現代要替 Boston Dynamics 的 Atlas 供應致動器（池子裡有一則停放）。Tesla 向三花下 6.85 億美元致動器訂單是傳聞。
- 來源：https://www.mckinsey.com/industries/industrials-and-electronics/our-insights/turning-humanoid-supply-chain-constraints-into-billion-dollar-wins ／ https://www.scmp.com/tech/big-tech/article/3341229/chinas-eyou-opens-worlds-first-automated-line-humanoid-robot-joints

### 6. aibio → FYI

- 窗內沒有新事件過三問（付錢的是 AI 程式、買的是量跟著 AI 走的實體輸入、落得到一層或具名供應商）。找到的都是更早的：Tahoe、Arc、Biohub 2026-01-12 合作做比 Tahoe-100M 多四倍擾動的單細胞資料集（新資料集的定序與樣本製備夥伴沒有具名；前一版是 Parse 製備、Ultima 定序）；Arc 2026 虛擬細胞挑戰的資料用 10x Genomics Flex Apex 產生（Arc 10-01 文章，是選產品、不是量或價）。Ultima 仍未上市。
- 來源：https://www.businesswire.com/news/home/20260112974691/en/Tahoe-Therapeutics-Arc-Institute-and-Biohub-Partner-to-Generate-the-Largest-Perturbation-Dataset-for-Virtual-Cell-Models ／ https://www.10xgenomics.com/peer-perspectives/arcinstitute
- aibio 的外部雷達連兩輪 0 則：這個主題目前只靠互動掃描在看。

### 7. cooling → FYI

- 窗內沒有找到 11 月的快接頭或水冷板缺貨、擴產新聞。背景：Rubin 是 NVIDIA 第一代全液冷、無風扇；Vera Rubin 運算盤改用 1/2 吋快接頭（UQD08，GB300 是 1/4 吋 UQD04）。
- 來源：https://blogs.nvidia.com/blog/liquid-cooling-ai-factories/

## 使用者另問：股癌的看法能不能接進來

**量過再答：先不接。**

- 找得到的第三方整理：vocus「閱讀股癌」（https://vocus.cc/user/@read_gooaye）每集有總結、條列重點與帶時間碼的逐字稿，近兩個月照週三、週六各一集更新；另有幾個沙龍做重點整理（部分付費）。官方集數列表在 Podbean（https://www.podbean.com/itunes/1500839292），只有標題與簡介。
- **8 集（EP712–EP719，11-07～12-02）的總結點名的公司**：台積電、0050、輝達、軟銀、甲骨文——5 家全是大型股，**邊緣公司 0 家**。題材：太空運算／太空伺服器、資安、中國雲端、美國封鎖中國的海外算力、訂單遞延、缺貨漲價、二供、軟銀砍單、債券殖利率與信用違約交換。
- 對池子：太空資料中心、海外算力、軟銀這幾件，daily 的 X 早已帶進來（窗內各有 1–5 則）。也就是這 8 集對「哪些邊緣公司值得看」貢獻 0 則，對題材也沒有比 X 早。
- 為什麼不意外：節目聽眾很多、主持人習慣不點名小型股；我們要的是覆蓋薄的公司，被大節目講過的名字反而是「已定價嗎」那一題要更嚴的訊號。
- 真的要接的話會是開發項（新的 lead 來源）：只登記點名名冊外小公司的那幾句、不存逐字稿進 repo（第三方整理、版權不在我們）、新增對外主機要做 sandbox impact review。照這次的量，沒有案例撐得起排程。

## 建議 onboard 候選

- 無（見 Stage 0）。

## 新錨提案

- 無。TLVR 電感是 AI 算力叢集建置這個錨底下的一層，不是新的實體系統。

## 本次註冊的 lead

- `lead_a32fcef828cba82175455d09f09844a6`｜`theme_scan:outside`｜TLVR 電感
- `lead_cf26f11b882dfe09d685ec0e3a8f4681`｜`theme_scan:power`｜Cleveland-Cliffs 取向電工鋼擴產

## 待互動 session 驗證（本報告不給處置）

- 上一輪的 MLCC lead `lead_ab7d32804c7c5bccd783ea000a4f4cc2` 到今天仍是停放；這輪的電感是同一個叢集。查證：`python -c "from engine_b.leads import load; l=load()['leads']['lead_ab7d32804c7c5bccd783ea000a4f4cc2']; print(l['status'], l['triage'])"`
- AOI 長約的兩則停放（見 Topic 3）。
