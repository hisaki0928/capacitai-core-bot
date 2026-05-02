"""
Core Bot — refactored
- 設定は .env から読み込み（ハードコードなし）
- Guild 設定は /api/guilds から動的取得（DB ルーティング）
- !assign と ✅リアクションの案件作成を create_project() に統合
- スレッド内日付検知: 今日より未来の日付のみ有効（誤動作排除）
- 全 API リクエストに x-api-key ヘッダーを付加
"""

import discord
from discord.ext import commands, tasks
import gspread
from google.oauth2 import service_account
from googleapiclient.discovery import build
import aiohttp
from datetime import datetime, date
import datetime as dt_module # 互換性のため
import re
import os
import base64
import tempfile
from pathlib import Path
from dotenv import load_dotenv

# bot.py と同じディレクトリの .env を確実に読む
load_dotenv(dotenv_path=Path(__file__).parent / ".env")

# ──────────────────────────────────────────────────────────────────────────────
# 設定（すべて環境変数から取得）
# ──────────────────────────────────────────────────────────────────────────────
TOKEN                = os.environ["DISCORD_BOT_TOKEN"]
MASTER_SHEET_ID      = os.environ["MASTER_SHEET_ID"]
VERCEL_API_URL       = os.environ.get("VERCEL_API_URL", "https://webapp-six-taupe.vercel.app")
CORE_API_KEY         = os.environ["CORE_API_KEY"]
DRIVE_MASTER_FOLDER  = "1l2E56yVQKwBJzrYMEPXJQHz6k8fW1lT2"  # 固定値・変更不要

# ──────────────────────────────────────────────────────────────────────────────
# Google API 認証
# GOOGLE_CREDENTIALS_B64 環境変数（base64）が優先。なければ credentials.json を読む。
# Railway など Secret File 非対応環境での運用を想定。
# ──────────────────────────────────────────────────────────────────────────────
_SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]

def _resolve_creds_file() -> str:
    """
    GOOGLE_CREDENTIALS_B64 env var があれば一時ファイルに展開して返す。
    なければ credentials.json のパスをそのまま返す。
    """
    b64 = os.environ.get("GOOGLE_CREDENTIALS_B64")
    if b64:
        data = base64.b64decode(b64)
        tmp = tempfile.NamedTemporaryFile(mode="wb", suffix=".json", delete=False)
        tmp.write(data)
        tmp.flush()
        return tmp.name
    return str(Path("credentials.json"))

_CREDS_FILE = _resolve_creds_file()

_creds = service_account.Credentials.from_service_account_file(_CREDS_FILE, scopes=_SCOPES)

# gspread は service_account() ヘルパーを使うと内部で google-auth を利用する
gs_client     = gspread.service_account(filename=_CREDS_FILE, scopes=_SCOPES)
drive_service = build("drive", "v3", credentials=_creds)

master_ss    = gs_client.open_by_key(MASTER_SHEET_ID)
config_sheet = master_ss.worksheet("サーバー設定")
xp_sheet     = master_ss.worksheet("共通XP")

# ──────────────────────────────────────────────────────────────────────────────
# Bot 初期化
# ──────────────────────────────────────────────────────────────────────────────
intents = discord.Intents.default()
intents.message_content = True
intents.members = True
bot = commands.Bot(command_prefix="!", intents=intents)

# ボットが管理するスレッドを追跡
# { thread_id: reply_message } — 起動中のみ保持（再起動でリセット）
_managed_threads: dict[int, str] = {}
# 既に自動返信済みのスレッドID（1スレッド1回のみ返信）
_replied_threads: set[int] = set()

# タスクリマインド用データ
# { thread_id: {"task": str, "user_id": int, "deadline": datetime, "guild_id": str} }
tasks_db: dict[int, dict] = {}

# ギルドごとのリマインド日数設定 { guild_id: [7, 3, 1] }
guild_reminder_days: dict[str, list[int]] = {}
DEFAULT_REMINDER_DAYS = [7, 3, 1]

# セッション内でリマインド済みの (thread_id, days_before) を記録（重複送信防止）
_reminded: set[tuple[int, int]] = set()

# ──────────────────────────────────────────────────────────────────────────────
# ヘルパー関数
# ──────────────────────────────────────────────────────────────────────────────

def _api_headers() -> dict:
    """全 Vercel API リクエストに付加する認証ヘッダー。"""
    return {
        "Content-Type": "application/json",
        "x-api-key": CORE_API_KEY,
    }


async def get_guild_config(guild_id: str) -> dict | None:
    """
    DB（Vercel API）からギルド設定を取得。
    フォールバック: スプレッドシートから取得。
    """
    try:
        async with aiohttp.ClientSession() as sess:
            url = f"{VERCEL_API_URL}/api/guilds?guildId={guild_id}"
            async with sess.get(url, headers=_api_headers(), timeout=aiohttp.ClientTimeout(total=5)) as r:
                if r.status == 200:
                    data = await r.json()
                    return data.get("guild")
    except Exception as e:
        print(f"[get_guild_config] API error: {e}")

    # フォールバック: スプレッドシート
    # 列構造: [0]=guild_id, [1]=sheet_id, [2]=guild_name,
    #          [3]=board_channel_id, [4]=progress_channel_id, [5]=drive_folder_id (任意)
    try:
        cell = config_sheet.find(str(guild_id))
        row  = config_sheet.row_values(cell.row)
        # 列構造:
        #   [0] guild_id  [1] sheet_id  [2] guild_name
        #   [3] board_channel_id  [4] progress_channel_id
        #   [5] drive_folder_id  [6] thread_reply_message
        # row[1] は spreadsheet ID（フォルダIDではない）— driveFolderId には使わない
        return {
            "boardChannelId":      row[3] if len(row) > 3 else None,
            "progressChannelId":   row[4] if len(row) > 4 else None,
            "driveFolderId":       row[5] if len(row) > 5 and row[5] else None,
            "threadReplyMessage":  row[6] if len(row) > 6 and row[6] else None,
            "customMessage":       None,
        }
    except Exception:
        return None


def get_member_email(member_id: str) -> str | None:
    """XP シートからメンバーのメールアドレスを取得。"""
    try:
        cell = xp_sheet.find(str(member_id))
        row  = xp_sheet.row_values(cell.row)
        return row[2].strip() if len(row) > 2 and row[2].strip() else None
    except Exception:
        return None


def create_drive_folder(project_name: str, parent_id: str | None = None) -> str:
    """
    Google Drive に案件フォルダ（4層構造）を作成し、ルートフォルダの ID を返す。
    parent_id が未指定ならデフォルトの DRIVE_MASTER_FOLDER を使用する。
    """
    target_parent = parent_id or DRIVE_MASTER_FOLDER

    root_meta = {
        "name":     f"{datetime.now().strftime('%m%d')}_{project_name}",
        "mimeType": "application/vnd.google-apps.folder",
        "parents":  [target_parent],
    }
    root_id = drive_service.files().create(body=root_meta, fields="id").execute()["id"]

    for sub in ["01_生素材", "02_プロジェクト", "03_書き出し", "04_完成原盤"]:
        drive_service.files().create(
            body={"name": sub, "mimeType": "application/vnd.google-apps.folder", "parents": [root_id]},
            fields="id",
        ).execute()

    return root_id


_DEFAULT_REPLY = "担当者からの確認をお待ちください。"


async def create_project(
    *,
    guild_id:       str,
    project_name:   str,
    member:         discord.Member,
    user_email:     str,
    parent_ch:      discord.TextChannel,
    drive_id:       str | None = None,
    assign_type:    str = "reaction",
    custom_message: str | None = None,
    reply_message:  str | None = None,
) -> dict:
    """
    案件スレッド作成 → Drive フォルダ作成 → 権限付与 → Vercel 送信。
    !assign と ✅リアクション両方から呼ばれる共通ロジック。
    reply_message: スレッド内でユーザーが初めて発言した際に自動返信するメッセージ。
    Returns: {"thread": Thread, "drive_url": str}
    """
    # スレッドタイトルは「案件名」を主体にする
    prefix = "【指名】" if assign_type == "assign" else "【案件】"
    thread = await parent_ch.create_thread(
        name=f"{prefix}{project_name}",
        type=discord.ChannelType.public_thread,
    )
    if assign_type == "assign":
        await thread.add_user(member)

    # スレッドを管理対象に登録（自動返信用）
    _managed_threads[thread.id] = reply_message or _DEFAULT_REPLY

    # リマインド用にタスク情報を初期登録（納期は後ほど message から取得）
    tasks_db[thread.id] = {
        "task":     project_name,
        "user_id":  member.id,
        "deadline": None,
        "guild_id": guild_id,
    }

    # Drive フォルダ
    root_id = create_drive_folder(project_name, parent_id=drive_id)
    drive_url = f"https://drive.google.com/drive/folders/{root_id}"

    # Drive 権限付与
    try:
        drive_service.permissions().create(
            fileId=root_id,
            body={"type": "user", "role": "writer", "emailAddress": user_email},
        ).execute()
    except Exception as e:
        await thread.send(f"⚠️ ドライブ権限付与に失敗しました。メアドを確認してください。({e})")

    # Vercel API へ送信
    payload = {
        "guildId":     guild_id,
        "ProjectName": project_name,
        "WorkerName":  member.display_name,
        "ThreadID":    str(thread.id),
        "DriveURL":    drive_url,
        "Status":      "進行中",
        "assignType":  assign_type,
        "CreatedAt":   datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    try:
        async with aiohttp.ClientSession() as sess:
            await sess.post(
                f"{VERCEL_API_URL}/api/tasks",
                json=payload,
                headers=_api_headers(),
                timeout=aiohttp.ClientTimeout(total=8),
            )
    except Exception as e:
        print(f"[create_project] Vercel send error: {e}")

    msg = custom_message or f"🚀 {member.mention} 準備完了！\n📁 ドライブ: {drive_url}\n\n**納期（例：04/15）をチャットしてください！**"
    await thread.send(msg)

    return {"thread": thread, "drive_url": drive_url}


def parse_future_date(text: str) -> date | None:
    """
    テキスト中の MM/DD 形式の日付を検索し、今日より未来の日付のみ返す。
    文脈を無視せず「今日より未来」を厳格にチェック（誤動作排除）。
    """
    today = date.today()
    for match in re.finditer(r'\b(\d{1,2})/(\d{1,2})\b', text):
        mo, da = int(match.group(1)), int(match.group(2))
        if not (1 <= mo <= 12 and 1 <= da <= 31):
            continue
        # 当年で構成
        try:
            candidate = date(today.year, mo, da)
        except ValueError:
            continue
        # 今日以前なら翌年
        if candidate <= today:
            try:
                candidate = date(today.year + 1, mo, da)
            except ValueError:
                continue
        return candidate
    return None


@tasks.loop(hours=24)  # 24時間ごとに実行
async def deadline_check():
    today = dt_module.date.today()
    for thread_id, info in list(tasks_db.items()):
        deadline = info.get("deadline")
        if not deadline:
            continue

        # deadline は datetime → date に統一して比較
        dl_date = deadline.date() if isinstance(deadline, dt_module.datetime) else deadline
        diff = (dl_date - today).days  # 今日から何日後か（0=当日, 負=超過）

        guild_id      = str(info.get("guild_id", ""))
        reminder_days = guild_reminder_days.get(guild_id, DEFAULT_REMINDER_DAYS)

        # 設定されたいずれかの日数前 or 当日 にリマインド
        should_remind = (diff in reminder_days) or (diff == 0)
        if not should_remind:
            continue

        key = (thread_id, diff)
        if key in _reminded:
            continue  # このセッションで既に送信済み

        channel = bot.get_channel(thread_id)
        if not channel:
            continue
        try:
            user      = await bot.fetch_user(info["user_id"])
            days_text = f"**{diff}日前**" if diff > 0 else "**本日が期限**"
            label     = "⚠️" if diff <= 1 else ("🔔" if diff <= 3 else "📅")
            await channel.send(
                f"{label} {user.mention} 納期リマインド！\n"
                f"**{info['task']}** の期限まであと {days_text} です。\n"
                f"（期限: {dl_date.strftime('%m/%d')} ／ 設定: {', '.join(str(d) + '日前' for d in reminder_days)}）"
            )
            _reminded.add(key)
        except Exception as e:
            print(f"[deadline_check] Error: {e}")


# ──────────────────────────────────────────────────────────────────────────────
# イベント
# ──────────────────────────────────────────────────────────────────────────────

def _load_reminder_settings():
    """スプレッドシートの全行からリマインド設定（列8）を読み込む。"""
    try:
        rows = config_sheet.get_all_values()
        for row in rows[1:]:  # ヘッダースキップ
            if not row or not row[0]:
                continue
            gid = str(row[0]).strip()
            reminder_col = row[7].strip() if len(row) > 7 and row[7].strip() else ""
            if reminder_col:
                try:
                    days = sorted(
                        set(int(d.strip()) for d in reminder_col.split(",") if d.strip().isdigit()),
                        reverse=True,
                    )
                    if days:
                        guild_reminder_days[gid] = days
                except Exception:
                    pass
        print(f"[reminder] 設定読み込み完了: {len(guild_reminder_days)} サーバー")
    except Exception as e:
        print(f"[reminder] 設定読み込みエラー: {e}")


@bot.event
async def on_ready():
    print(f"Logged in as {bot.user.name}")
    print("--- Core System: Online ---")
    _load_reminder_settings()
    if not deadline_check.is_running():
        deadline_check.start()
        print("--- Deadline Check: Started ---")


@bot.event
async def on_guild_join(guild: discord.Guild):
    """新しいサーバーに参加したときにセットアップガイドを送信。"""
    # スプレッドシートに自動登録（既存行があれば更新、なければ追加）
    guild_id = str(guild.id)
    try:
        cell = config_sheet.find(guild_id)
        config_sheet.update_cell(cell.row, 3, guild.name)
    except Exception:
        config_sheet.append_row([guild_id, "", guild.name, "", ""])

    # Web API にも登録
    try:
        async with aiohttp.ClientSession() as sess:
            await sess.post(
                f"{VERCEL_API_URL}/api/guilds",
                json={"guildId": guild_id, "name": guild.name},
                headers=_api_headers(),
                timeout=aiohttp.ClientTimeout(total=5),
            )
    except Exception:
        pass

    # 最初に書き込めるテキストチャンネルにセットアップガイドを送信
    manual_url = f"{VERCEL_API_URL}/manual"
    dashboard_url = f"{VERCEL_API_URL}/dashboard/{guild_id}"

    embed = discord.Embed(
        title="👋 Core へようこそ！",
        description=(
            "案件管理 Bot **Core** がサーバーに参加しました。\n"
            "以下の手順でセットアップを行ってください。"
        ),
        color=0x00FFFF,
    )
    embed.add_field(
        name="① 募集ボードを設定",
        value="案件を投稿するチャンネルで\n`!set_board` を実行",
        inline=False,
    )
    embed.add_field(
        name="② 進行チャンネルを設定",
        value="スレッドを投下するチャンネルで\n`!set_progress` を実行",
        inline=False,
    )
    embed.add_field(
        name="③ メンバー登録（任意）",
        value="`!register_email [Gmail]` でGmail登録するとGoogle連携が有効になります",
        inline=False,
    )
    embed.add_field(
        name="📊 ダッシュボード",
        value=f"[{dashboard_url}]({dashboard_url})\n案件の一覧・ステータス管理はここで",
        inline=False,
    )
    embed.add_field(
        name="📄 セットアップマニュアル",
        value=f"[{manual_url}]({manual_url})\n詳細な設定方法と使い方はこちら",
        inline=False,
    )
    embed.set_footer(text="困ったときは !guide で使い方を確認できます。")

    for ch in guild.text_channels:
        if ch.permissions_for(guild.me).send_messages:
            try:
                await ch.send(embed=embed)
            except Exception:
                pass
            break


@bot.event
async def on_message(message: discord.Message):
    # ボット自身の発言には一切反応しない（無限ループ防止）
    if message.author == bot.user:
        return

    if isinstance(message.channel, discord.Thread):
        thread_id = message.channel.id

        # ── 1. 管理スレッドへの初回ユーザー発言 → 自動返信 ─────────────────
        if thread_id in _managed_threads and thread_id not in _replied_threads:
            _replied_threads.add(thread_id)
            reply = _managed_threads[thread_id]
            await message.channel.send(reply)

        # ── 2. 未来日付検知 → 納期を Vercel に送信 ──────────────────────────
        future_date = parse_future_date(message.content)
        if future_date is not None:
            deadline_str = future_date.strftime("%m/%d")
            payload = {
                "ThreadID": str(thread_id),
                "Deadline": deadline_str,
                "guildId":  str(message.guild.id) if message.guild else None,
                "action":   "update_deadline",
            }
            try:
                async with aiohttp.ClientSession() as sess:
                    resp = await sess.patch(
                        f"{VERCEL_API_URL}/api/tasks/deadline",
                        json=payload,
                        headers=_api_headers(),
                        timeout=aiohttp.ClientTimeout(total=8),
                    )
                    print(f"[deadline] {resp.status} for thread {thread_id} → {deadline_str}")
            except Exception as e:
                print(f"[deadline] API error: {e}")

            await message.add_reaction("📅")
            await message.channel.send(
                f"✅ 納期を `{deadline_str}` に設定しました。アプリに反映済みです！"
            )

            # リマインド用データベースを更新
            if thread_id in tasks_db:
                # MM/DD を datetime に変換（当年想定、過去なら翌年）
                year = date.today().year
                try:
                    dt = dt_module.datetime(year, future_date.month, future_date.day)
                    if dt.date() < date.today():
                        dt = dt.replace(year=year + 1)
                    tasks_db[thread_id]["deadline"] = dt
                except ValueError:
                    pass

    await bot.process_commands(message)


@bot.event
async def on_raw_reaction_add(payload: discord.RawReactionActionEvent):
    if payload.user_id == bot.user.id or str(payload.emoji) != "✅":
        return

    guild_id = str(payload.guild_id)
    config   = await get_guild_config(guild_id)
    if not config:
        return

    board_ch_id    = config.get("boardChannelId") or config.get("board_channel_id")
    progress_ch_id = config.get("progressChannelId") or config.get("progress_channel_id")
    # DB設定にフォルダIDがなければ env var にフォールバック
    drive_folder   = config.get("driveFolderId") or os.environ.get("DRIVE_MASTER_FOLDER_ID", "")
    custom_msg     = config.get("customMessage")
    reply_msg      = config.get("threadReplyMessage") or _DEFAULT_REPLY

    if not board_ch_id or str(payload.channel_id) != str(board_ch_id):
        return

    if not progress_ch_id:
        return
    if not drive_folder:
        channel = bot.get_channel(payload.channel_id)
        if channel:
            await channel.send(
                "⚠️ Drive フォルダIDが未設定です。.env の `DRIVE_MASTER_FOLDER_ID` を正しいフォルダIDに設定してください。",
                delete_after=15,
            )
        return

    member = payload.member
    channel = bot.get_channel(payload.channel_id)
    message = await channel.fetch_message(payload.message_id)
    project_name = message.content[:50].strip()

    user_email = get_member_email(str(member.id))
    if not user_email:
        await channel.send(
            f"⚠️ {member.mention}さん、先に `!register_email [Gmail]` を実行してください。",
            delete_after=10,
        )
        return

    parent_ch = bot.get_channel(int(progress_ch_id))
    try:
        await create_project(
            guild_id=guild_id,
            project_name=project_name,
            member=member,
            user_email=user_email,
            parent_ch=parent_ch,
            drive_id=drive_folder,
            assign_type="reaction",
            custom_message=custom_msg,
            reply_message=reply_msg,
        )
    except Exception as e:
        await channel.send(f"⚠️ 案件作成に失敗しました: {e}", delete_after=15)


# ──────────────────────────────────────────────────────────────────────────────
# 管理者コマンド
# ──────────────────────────────────────────────────────────────────────────────

@bot.command()
@commands.has_permissions(administrator=True)
async def assign(ctx: commands.Context, member: discord.Member, *, content: str):
    """【指名制】管理者が部下を指定して案件を強制発行 (!assign @メンバ [MM/DD] 案件名)"""
    guild_id = str(ctx.guild.id)
    config   = await get_guild_config(guild_id)

    if not config:
        await ctx.send("⚠️ このサーバーの設定が見つかりません。`!link_sheet` で設定してください。")
        return

    # 納期が含まれているかチェック (MM/DD形式)
    deadline_match = re.match(r'^(\d{1,2}/\d{1,2})\s+(.*)$', content)
    if deadline_match:
        deadline_str = deadline_match.group(1)
        project_name = deadline_match.group(2)
    else:
        deadline_str = None
        project_name = content

    progress_ch_id = config.get("progressChannelId") or config.get("progress_channel_id")
    drive_folder   = config.get("driveFolderId") or os.environ.get("DRIVE_MASTER_FOLDER_ID", "")

    if not progress_ch_id or not drive_folder:
        await ctx.send("⚠️ 進行用チャンネルまたは Drive フォルダが未設定です。")
        return

    user_email = get_member_email(str(member.id))
    if not user_email:
        await ctx.send(f"⚠️ {member.mention} のメアドが未登録です。")
        return

    parent_ch = bot.get_channel(int(progress_ch_id))
    try:
        result = await create_project(
            guild_id=guild_id,
            project_name=project_name,
            member=member,
            user_email=user_email,
            parent_ch=parent_ch,
            drive_id=drive_folder,
            assign_type="assign",
        )
        thread = result["thread"]
        
        # 納期が指定されていれば tasks_db と Vercel を更新
        if deadline_str:
            future_date = parse_future_date(deadline_str)
            if future_date:
                # tasks_db 更新
                year = date.today().year
                dt = dt_module.datetime(year, future_date.month, future_date.day)
                if dt.date() < date.today():
                    dt = dt.replace(year=year + 1)
                tasks_db[thread.id]["deadline"] = dt
                
                # Vercel 更新
                payload = {
                    "ThreadID": str(thread.id),
                    "Deadline": deadline_str,
                    "guildId":  guild_id,
                    "action":   "update_deadline",
                }
                async with aiohttp.ClientSession() as sess:
                    await sess.patch(f"{VERCEL_API_URL}/api/tasks/deadline", json=payload, headers=_api_headers())

        await ctx.send(f"✅ {member.mention} を指名し、案件を作成しました。")
    except Exception as e:
        await ctx.send(f"⚠️ 案件作成に失敗しました: {e}")


@bot.command()
@commands.has_permissions(administrator=True)
async def link_sheet(ctx: commands.Context, url: str):
    """台帳スプレッドシートを紐付け"""
    sheet_id = url.split("/")[-2] if "/" in url else url
    guild_id = str(ctx.guild.id)
    try:
        cell = config_sheet.find(guild_id)
        config_sheet.update_cell(cell.row, 2, sheet_id)
    except Exception:
        config_sheet.append_row([guild_id, sheet_id, ctx.guild.name, "", ""])

    # DB にも同期
    try:
        async with aiohttp.ClientSession() as sess:
            await sess.post(
                f"{VERCEL_API_URL}/api/guilds",
                json={"guildId": guild_id, "name": ctx.guild.name},
                headers=_api_headers(),
                timeout=aiohttp.ClientTimeout(total=5),
            )
    except Exception:
        pass

    await ctx.send("✅ 台帳を紐付けました。")


@bot.command()
@commands.has_permissions(administrator=True)
async def set_board(ctx: commands.Context):
    """このチャンネルを募集ボードに設定"""
    guild_id = str(ctx.guild.id)
    try:
        cell = config_sheet.find(guild_id)
        config_sheet.update_cell(cell.row, 4, str(ctx.channel.id))
    except Exception:
        config_sheet.append_row([guild_id, "", ctx.guild.name, str(ctx.channel.id), ""])

    # DB にも同期
    try:
        async with aiohttp.ClientSession() as sess:
            await sess.post(
                f"{VERCEL_API_URL}/api/guilds",
                json={"guildId": guild_id, "name": ctx.guild.name, "boardChannelId": str(ctx.channel.id)},
                headers=_api_headers(),
                timeout=aiohttp.ClientTimeout(total=5),
            )
    except Exception:
        pass

    await ctx.send("✅ ここを『募集ボード』に設定しました。")


@bot.command()
@commands.has_permissions(administrator=True)
async def set_progress(ctx: commands.Context):
    """このチャンネルを案件スレッド投下先に設定"""
    guild_id = str(ctx.guild.id)
    try:
        cell = config_sheet.find(guild_id)
        config_sheet.update_cell(cell.row, 5, str(ctx.channel.id))
    except Exception:
        config_sheet.append_row([guild_id, "", ctx.guild.name, "", str(ctx.channel.id)])

    # DB にも同期
    try:
        async with aiohttp.ClientSession() as sess:
            await sess.post(
                f"{VERCEL_API_URL}/api/guilds",
                json={"guildId": guild_id, "name": ctx.guild.name, "progressChannelId": str(ctx.channel.id)},
                headers=_api_headers(),
                timeout=aiohttp.ClientTimeout(total=5),
            )
    except Exception:
        pass

    await ctx.send("✅ ここを『進行用チャンネル』に設定しました。")


@bot.command()
@commands.has_permissions(administrator=True)
async def set_reminder(ctx: commands.Context, *days: int):
    """
    納期リマインドを送る日数前を設定する。
    使い方: !set_reminder 7 3 1  → 7日前・3日前・1日前に通知
    """
    guild_id = str(ctx.guild.id)

    if not days:
        # 現在の設定を表示
        current = guild_reminder_days.get(guild_id, DEFAULT_REMINDER_DAYS)
        embed = discord.Embed(title="🔔 現在のリマインド設定", color=0x00FFFF)
        embed.add_field(
            name="通知タイミング",
            value="\n".join(f"📅 納期 **{d}日前**" for d in current),
        )
        embed.set_footer(text="変更: !set_reminder 7 3 1（スペース区切りで日数を指定）")
        await ctx.send(embed=embed)
        return

    # バリデーション（1〜60日の範囲）
    valid_days = sorted(set(d for d in days if 1 <= d <= 60), reverse=True)
    if not valid_days:
        await ctx.send("⚠️ 1〜60 の範囲で日数を指定してください。例: `!set_reminder 7 3 1`")
        return

    # メモリに保存
    guild_reminder_days[guild_id] = valid_days

    # スプレッドシートにも保存（列8 = index 7）
    reminder_str = ",".join(str(d) for d in valid_days)
    try:
        cell = config_sheet.find(guild_id)
        row  = config_sheet.row_values(cell.row)
        # 列が足りなければ空文字で埋める
        while len(row) < 8:
            row.append("")
        config_sheet.update_cell(cell.row, 8, reminder_str)
    except Exception:
        # 行がなければ新規追加
        config_sheet.append_row([guild_id, "", ctx.guild.name, "", "", "", "", reminder_str])

    embed = discord.Embed(
        title="✅ リマインド設定を更新しました",
        color=0x2ECC71,
    )
    embed.add_field(
        name="通知タイミング",
        value="\n".join(f"📅 納期 **{d}日前**" for d in valid_days),
    )
    embed.set_footer(text="再起動後も設定は維持されます。")
    await ctx.send(embed=embed)


@bot.command()
async def view_reminder(ctx: commands.Context):
    """このサーバーのリマインド設定を確認する。"""
    guild_id = str(ctx.guild.id)
    current  = guild_reminder_days.get(guild_id, DEFAULT_REMINDER_DAYS)
    embed    = discord.Embed(title="🔔 リマインド設定", color=0x00FFFF)
    embed.add_field(
        name="通知タイミング（このサーバー）",
        value="\n".join(f"📅 納期 **{d}日前**" for d in current),
        inline=False,
    )
    embed.set_footer(text="管理者は !set_reminder で変更できます。")
    await ctx.send(embed=embed)


@bot.command()
@commands.has_permissions(administrator=True)
async def view_config(ctx: commands.Context):
    """現在の設定を確認"""
    config = await get_guild_config(str(ctx.guild.id))
    embed  = discord.Embed(title="⚙️ Core 設定確認", color=0x00FFFF)
    if config:
        board_id    = config.get("boardChannelId") or config.get("board_channel_id") or "未設定"
        progress_id = config.get("progressChannelId") or config.get("progress_channel_id") or "未設定"
        board_ch    = bot.get_channel(int(board_id)) if board_id != "未設定" else None
        prog_ch     = bot.get_channel(int(progress_id)) if progress_id != "未設定" else None
        embed.add_field(name="募集ボード",    value=board_ch.mention if board_ch else board_id)
        embed.add_field(name="進行用チャンネル", value=prog_ch.mention if prog_ch else progress_id)
    else:
        embed.description = "設定が見つかりません。`!link_sheet`, `!set_board`, `!set_progress` で設定してください。"
    await ctx.send(embed=embed)


# ──────────────────────────────────────────────────────────────────────────────
# メンバーコマンド
# ──────────────────────────────────────────────────────────────────────────────

@bot.command()
async def register_email(ctx: commands.Context, email: str | None = None):
    """Gmail アドレスを登録"""
    if not email:
        await ctx.send("⚠️ `!register_email [Gmail]` と打ってください。")
        return
    email = email.strip()
    try:
        cell = xp_sheet.find(str(ctx.author.id))
        xp_sheet.update_cell(cell.row, 3, email)
        await ctx.send("✅ メアドを更新しました。")
    except Exception:
        xp_sheet.append_row([str(ctx.author.id), ctx.author.display_name, email, 0, 1, "見習い"])
        await ctx.send("✅ 新規登録完了！")


@bot.command()
async def status(ctx: commands.Context):
    """自分の XP・ランクを確認"""
    try:
        row   = xp_sheet.row_values(xp_sheet.find(str(ctx.author.id)).row)
        embed = discord.Embed(title=f"🎮 {row[1]} のステータス", color=0x00FFFF)
        embed.add_field(name="ランク",  value=f"Lv.{row[4]} [{row[5]}]")
        embed.add_field(name="累計 XP", value=row[3])
        await ctx.send(embed=embed)
    except Exception:
        await ctx.send("データがありません。`!register_email` から始めてください。")


@bot.command()
async def my_tasks(ctx: commands.Context):
    """ダッシュボードを開く（ロールに応じてメンバー/マネージャー画面が表示される）"""
    guild_id = str(ctx.guild.id)
    url      = f"{VERCEL_API_URL}/app/{guild_id}"
    embed = discord.Embed(
        title="🏠 CapacitAI ダッシュボード",
        description=(
            f"Discordのロールに応じた画面が表示されます。\n\n"
            f"[ダッシュボードを開く]({url})"
        ),
        color=0x9B59B6,
    )
    embed.add_field(
        name="メンバー画面",
        value="タスク管理・キャパ確認・SOS・設定",
        inline=True,
    )
    embed.add_field(
        name="マネージャー画面",
        value="チーム監視・タスク割り当て・設定",
        inline=True,
    )
    embed.set_footer(text="Discord でログインするとロールが自動判定されます")
    await ctx.send(embed=embed)


@bot.command()
@commands.has_permissions(administrator=True)
async def team_tasks(ctx: commands.Context):
    """チーム管理ダッシュボードを開く（管理者用ショートカット）"""
    guild_id = str(ctx.guild.id)
    url      = f"{VERCEL_API_URL}/app/{guild_id}"
    embed = discord.Embed(
        title="👔 チームキャパシティ管理",
        description=f"Discordでログインするとマネージャー画面が表示されます。\n\n[ダッシュボードを開く]({url})",
        color=0xF39C12,
    )
    await ctx.send(embed=embed)


@bot.command()
async def dashboard(ctx: commands.Context):
    """サーバー専用ダッシュボードを表示（統一URL）"""
    guild_id = str(ctx.guild.id)
    url = f"{VERCEL_API_URL}/app/{guild_id}"
    
    embed = discord.Embed(
        title="📊 サーバー専用ダッシュボード",
        description=f"このサーバーの案件状況をWebで確認・管理できます。\n\n[ダッシュボードを開く]({url})",
        color=0x00FFFF
    )
    embed.set_footer(text="※ログイン不要で閲覧・編集可能です。")
    await ctx.send(embed=embed)


@bot.command()
async def guide(ctx: commands.Context):
    """使い方ガイド（更新版）"""
    embed = discord.Embed(title="🎬 Core マニュアル", color=0x00FFFF)
    embed.add_field(name="1. 登録", value="`!register_email [Gmail]`")
    embed.add_field(name="2. 参加", value="案件に ✅ スタンプを押す")
    embed.add_field(name="3. 進行", value="スレッドで納期（例: 04/15）を打つとアプリに反映")
    # 追加分
    embed.add_field(name="4. 振分（管理用）", value="`!assign @担当者 [納期] 案件名`", inline=False)
    embed.add_field(name="5. 自分のタスク", value="`!my_tasks` → 個人タスク管理ページ", inline=False)
    embed.add_field(name="6. チーム管理（管理者）", value="`!team_tasks` → メンバーキャパ管理ページ", inline=False)
    embed.add_field(name="7. リマインド確認", value="`!view_reminder`", inline=False)
    embed.add_field(name="💡 通知（管理者設定）", value="`!set_reminder 7 3 1` で納期7日前・3日前・1日前に自動リマインド", inline=False)
    
    await ctx.send(embed=embed)


bot.run(TOKEN)
