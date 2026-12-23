# Threads 新貼文自動轉貼到 Discord

你自己的 Threads 帳號一發新貼文，GitHub 會在 30 分鐘內把它貼到留白草堂 Discord 的指定頻道。
貼出來是一張卡片：貼文文字、圖片（輪播最多 4 張、影片用封面圖），點標題會開到 Threads 原文。

- 全部免費，不用一直開著機器人。
- Threads 的權杖會自動換成長期的，之後每週自動續期，不用每 60 天手動換。
- 會記住貼過哪些，不會重複貼；第一次啟動時不會把舊貼文全部灌進頻道。
- 預設只貼你自己的主貼文：回覆不貼，轉發別人的貼文不貼，引用貼文會貼（都可以改）。

> 權杖、應用程式密鑰、webhook 網址這三樣，都只貼到 GitHub 的 Secrets，不要貼到聊天、Discord 或任何地方。

設定總共六步，第一到第四步在 Meta 和 Discord，第五、六步在 GitHub。大約 20～30 分鐘。

---

## 第一步：在 Meta 開發者後台建立應用程式

1. 用電腦打開 <https://developers.facebook.com/>，用你的 Facebook 帳號登入（第一次用會要你註冊成開發者，照畫面完成即可）。
2. 右上角「我的應用程式」→「建立應用程式」。
3. 應用程式名稱填「留白草堂轉貼」之類的名字，聯絡信箱填你的信箱。
4. 「使用案例」選 **存取 Threads API**（英文介面是 *Access the Threads API*）。
5. 商家（商家資產管理組合）的步驟選不連結、直接跳過。
6. 一路下一步，按「建立應用程式」。

建好之後，在應用程式主控台：

7. 左邊「使用案例」→「存取 Threads API」→「自訂」。
   - 「權限」：`threads_basic` 會自動勾好，**其他都不用加**（這個程式只讀你的貼文，不會幫你發文）。
   - 「設定」：找到 **Threads 應用程式密鑰**（Threads App Secret），先知道它在哪就好，第五步會按「顯示」把它複製到 GitHub。
     如果這頁要求填回呼網址（Redirect / 解除安裝 / 刪除），三欄都可以填你的官網網址，例如 `https://liubai-caotang.onrender.com/`，然後儲存。
8. 回到主控台，如果有「完成自訂」的按鈕，按下去。

## 第二步：把你的 Threads 帳號加成測試人員

應用程式還在開發模式，只有測試人員可以授權給它，所以要先把自己加進去。

1. 應用程式主控台左邊「應用程式角色」→「角色」→「新增人員」。
2. 選 **Threads 測試人員**（Threads Tester），輸入你的 Threads 帳號名稱，送出。
3. 打開 Threads（網頁或 App 都可以）：設定 → 帳號 → **網站權限** → 「邀請」分頁 → 接受剛剛的邀請。

## 第三步：產生 Threads 權杖

> 這一步拿到的權杖只有 1 小時有效。請在 1 小時內做完第五步填進 GitHub、並做第六步試跑一次，程式會自動把它換成 60 天的長期權杖，之後自己續期。
> 所以建議先做第四步（Discord）和第五步的建倉庫，最後才做這一步。

1. 打開 Graph API Explorer：<https://developers.facebook.com/tools/explorer/>
2. 右邊「Meta App」選你剛建的「留白草堂轉貼」。
3. 把 API 版本那個下拉選單切到 **threads.net**。
4. 按 **Generate Threads Access Token**，用你的 Threads 帳號登入並按允許。
5. 想確認的話，上面網址列填 `me?fields=id,username` 按 Submit，應該會看到你的帳號名稱。
6. 按權杖旁邊的複製，**直接**到第五步貼進 GitHub Secret `THREADS_ACCESS_TOKEN`。

## 第四步：在 Discord 頻道建立 webhook

1. 在「留白草堂」伺服器，對要放 Threads 貼文的頻道按齒輪（編輯頻道）。
2. 「整合」→「Webhook」→「新 Webhook」。
3. 名稱可以改成「米凱利斯 Threads」，也可以換頭像（轉貼時就會用這個名字和頭像）。確認頻道是對的。
4. 按「複製 Webhook 網址」，**直接**到第五步貼進 GitHub Secret `DISCORD_WEBHOOK_URL`。

## 第五步：GitHub 倉庫與 Secrets

倉庫裡要有這些檔案（Claude 可以幫你建好並放進去）：

```
bot/threads_to_discord.py
.github/workflows/threads-to-discord.yml
README.md
```

到倉庫頁面 → **Settings** → 左邊 **Secrets and variables** → **Actions** → 「Secrets」分頁 → **New repository secret**，新增三個：

| 名稱（照抄，大寫） | 內容 |
|---|---|
| `THREADS_APP_SECRET` | 第一步的 Threads 應用程式密鑰（按「顯示」後複製） |
| `DISCORD_WEBHOOK_URL` | 第四步複製的 webhook 網址 |
| `THREADS_ACCESS_TOKEN` | 第三步產生的權杖 |

### 可選設定（不設也能用）

同一頁換到「Variables」分頁 → **New repository variable**：

| 名稱 | 用途 | 例子 |
|---|---|---|
| `DISCORD_MESSAGE` | 每則轉貼上方加一句話，可以提及身分組 | `<@&123456789012345678> 米凱發新串文了！` |
| `DISCORD_EMBED_TITLE` | 卡片標題，預設「Threads 新貼文」 | `米凱利斯的新串文` |
| `INCLUDE_REPOSTS` | 轉發別人的貼文也要貼，填 `true` | `true` |
| `INCLUDE_QUOTES` | 引用貼文不要貼，填 `false` | `false` |

身分組 ID 的拿法：Discord 設定 → 進階 → 打開「開發者模式」，再到伺服器設定 → 身分組，對身分組按右鍵 →「複製身分組 ID」，寫成 `<@&ID>`。

## 第六步：試跑一次

1. 倉庫上方 **Actions** 分頁。第一次進來如果看到要你啟用 workflow 的按鈕，按下去。
2. 左邊點「Threads 轉貼到 Discord」→ 右邊 **Run workflow**。
3. 勾「測試：把最新一篇貼到 Discord」→ 按綠色的 Run workflow。
4. 等一兩分鐘，出現綠色勾勾，Discord 頻道就會出現你最新的一篇。

成功之後就不用管它了：每 30 分鐘自動檢查一次，有新貼文就貼過去。
（第一次執行時，它會先記住你現有的貼文，之後發的才會轉貼。）

---

## 常見問題

**執行失敗（紅色叉叉）怎麼辦？**
GitHub 會寄信通知你。點進那次執行，看「檢查新貼文並轉貼」那一步的紅字：

- 「Threads 權杖失效或過期（錯誤 190）」：重做第三步，產生新權杖，到 Secrets 把 `THREADS_ACCESS_TOKEN` 更新（Update），然後照第六步跑一次。程式會發現你換了權杖，自動改用新的。
- 「Discord webhook 網址無效」：webhook 被刪了，重做第四步並更新 `DISCORD_WEBHOOK_URL`。
- 「GitHub Secrets 還沒填」：照第五步把缺的補上。

**權杖真的不用每 60 天換嗎？**
不用。程式每 7 天會自動續期一次（官方規定權杖滿 24 小時後、到期前都可以續）。只有在超過 60 天都沒有成功續期（例如這個 workflow 被停用很久）才會失效，那時重做第三步就好。

**如果我在 Meta 重設了應用程式密鑰？**
存起來的權杖是用應用程式密鑰加密的，換了密鑰就解不開。請同時更新 `THREADS_APP_SECRET`，並重做第三步更新 `THREADS_ACCESS_TOKEN`。

**會用掉多少 GitHub 免費額度？**
私人倉庫的 GitHub Actions 每月有免費額度（一般 Linux 主機大約 2,000 分鐘）。這個 workflow 每次只跑十幾秒，但保守估計每次算 1 分鐘，每 30 分鐘一次大約一個月 1,440 分鐘，和你其他私人倉庫（例如官網建置）共用。
想更省，可以改 `.github/workflows/threads-to-discord.yml` 裡的 `cron`，例如只在台灣時間早上 8 點到半夜 2 點檢查：`"7,37 0-17 * * *"`（GitHub 用 UTC 時間，台灣時間減 8 小時）。夜裡發的貼文就會在早上 8 點後補貼。

**為什麼有時候晚了十幾分鐘才貼？**
GitHub 的排程本來就常常延遲幾分鐘到十幾分鐘，尖峰時段更久，這是正常的。

**倉庫裡多了一個 bot-state 分支？**
那是程式存「貼過哪些」的紀錄，權杖是加密後才存進去的。不要刪它，刪了會被當成第一次執行（不會重貼舊文，但要重新記錄）。

**想暫停轉貼？**
Actions 分頁 → 點「Threads 轉貼到 Discord」→ 右上「⋯」→ Disable workflow。要恢復再按 Enable。

---

用到的官方資料：
[Threads API：讀取使用者貼文](https://developers.facebook.com/documentation/threads/retrieve-and-discover-posts/retrieve-posts)、
[長期權杖與續期](https://developers.facebook.com/documentation/threads/get-started/long-lived-tokens)、
[Threads API 入門](https://developers.facebook.com/documentation/threads/get-started)
