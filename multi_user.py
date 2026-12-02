import pathlib
import py_compile
import re
import sys

p = pathlib.Path("bot.py")
if not p.exists():
    print("XATO: bot.py topilmadi. Avval cd C:\\english_bot qiling.")
    sys.exit(1)
s = p.read_text(encoding="utf-8").replace("\t", "    ")
if "def user_results(" in s:
    print("Bot allaqachon hamma foydalanuvchi uchun sozlangan. Hech narsa o'zgartirilmadi.")
    sys.exit(0)


def fail(msg):
    print("XATO:", msg)
    print("Fayl o'zgartirilmadi. Shu xabarni menga yuboring.")
    sys.exit(1)


# 1) faqat egasiga cheklov olib tashlanadi
for pat in (r"^router\.message\.filter\(F\.from_user\.id == MY_ID\).*\n",
            r"^router\.callback_query\.filter\(F\.from_user\.id == MY_ID\).*\n"):
    s, n = re.subn(pat, "", s, count=1, flags=re.M)
    if n == 0:
        fail("egasiga cheklov qatori topilmadi: " + pat)
s = s.replace("router = Router()\n", "router = Router()  # bot hamma foydalanuvchi uchun ochiq\n", 1)

# 2) MY_ID endi majburiy emas (u faqat bot ishga tushganda xabar olish uchun)
s, n = re.subn(r'^if TOKEN == "BU_YERGA_BOT_TOKEN" or MY_ID == 0:\n', 'if TOKEN == "BU_YERGA_BOT_TOKEN":\n', s, count=1, flags=re.M)
if n == 0:
    fail("token tekshiruvi topilmadi")
s, n = re.subn(r'^(\s*)print\("XATO: BOT_TOKEN va MY_ID sozlanmagan[^\n]*\)\n',
               lambda m: m.group(1) + 'print("XATO: BOT_TOKEN sozlanmagan. Render\'da Environment bo\'limiga kiriting.")\n', s, count=1, flags=re.M)
if n == 0:
    fail("token xatosi matni topilmadi")

s, n = re.subn(r'^( +)await bot\.send_message\(MY_ID, (.*)\)\n',
               lambda m: f"{m.group(1)}if MY_ID:\n{m.group(1)}    await bot.send_message(MY_ID, {m.group(2)})\n", s, count=1, flags=re.M)
if n == 0:
    fail("bot ishga tushganda xabar yuborish qatori topilmadi")

# 3) natijalar va reyting: har bir foydalanuvchi uchun alohida + umumiy reyting
a = s.find("# ---------- NATIJALAR VA REYTING")
b = s.find("# ---------- WHISPER")
if a < 0 or b < 0 or b < a:
    fail("natijalar bloki topilmadi")
RESULTS_BLOCK = '''# ---------- NATIJALAR VA REYTING (har bir foydalanuvchi uchun) ----------
def load_results() -> list:
    try:
        data = json.loads(RESULTS_FILE.read_text(encoding="utf-8"))
    except Exception:
        return []
    for r in data:  # eski natijalar (faqat egasiniki) uchun
        r.setdefault("uid", MY_ID)
        r.setdefault("name", "Egasi")
    return data


RESULTS: list = load_results()


def save_results():
    del RESULTS[:-5000]  # faqat oxirgi 5000 ta natija saqlanadi
    try:
        RESULTS_FILE.write_text(json.dumps(RESULTS, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception:
        logging.exception("Natijalarni saqlab bo'lmadi")


def user_results(uid: int) -> list:
    return [r for r in RESULTS if r["uid"] == uid]


def streak_days(uid: int) -> int:
    days = {datetime.fromtimestamp(r["ts"]).date() for r in user_results(uid)}
    d = date.today()
    if d not in days:
        d -= timedelta(days=1)  # bugun hali mashq qilmagan bo'lsa, kechagidan sanaymiz
    n = 0
    while d in days:
        n += 1
        d -= timedelta(days=1)
    return n


def short(title: str, n: int = 24) -> str:
    return title if len(title) <= n else title[: n - 1] + "…"


def leaderboard() -> list:
    """Foydalanuvchilar reytingi: oxirgi 10 urinish o'rtachasi (kamida 3 ta urinish bo'lsa)."""
    by_user: dict = {}
    for r in RESULTS:
        by_user.setdefault(r["uid"], []).append(r)
    rows = []
    for uid, rs in by_user.items():
        if len(rs) < 3:
            continue
        rs = sorted(rs, key=lambda x: x["ts"])
        last = [x["acc"] for x in rs[-10:]]
        rows.append((sum(last) / len(last), len(rs), uid, rs[-1].get("name") or "Noma'lum"))
    rows.sort(key=lambda x: (-x[0], -x[1]))
    return rows


def rating_text(uid: int) -> str:
    medals = ["🥇", "🥈", "🥉"]
    lines = ["🏆 Umumiy reyting (oxirgi 10 urinish o'rtachasi)", ""]
    board = leaderboard()
    if board:
        for i, (avg, n, u, name) in enumerate(board[:10]):
            mark = medals[i] if i < 3 else f"{i + 1}."
            you = "  ← siz" if u == uid else ""
            lines.append(f"{mark} {short(name, 18)} · {round(avg)}% · {n} ta{you}")
        pos = next((i + 1 for i, row in enumerate(board) if row[2] == uid), None)
        if pos and pos > 10:
            lines.append(f"Sizning o'rningiz: {pos}")
    else:
        lines.append("Hali reytingga hech kim kirmagan (kamida 3 ta urinish kerak).")

    mine = user_results(uid)
    lines += ["", "👤 Sizning natijalaringiz"]
    if not mine:
        lines.append("Hali natija yo'q. Avval bitta matnni o'qib ko'ring: /start")
        return "\\n".join(lines)
    accs = [r["acc"] for r in mine]
    lines += [
        f"• Jami urinishlar: {len(mine)}",
        f"• O'rtacha natija: {round(sum(accs) / len(accs))}%",
        f"• Eng yaxshi natija: {max(accs)}%",
        f"• Ketma-ket kunlar: {streak_days(uid)} 🔥",
    ]
    lines += ["", "🕒 Oxirgi natijalar"]
    for r in reversed(mine[-5:]):
        d = datetime.fromtimestamp(r["ts"]).strftime("%d.%m %H:%M")
        lines.append(f"• {r['acc']}% · {short(r['title'])} · {d}")
    return "\\n".join(lines)


'''
s = s[:a] + RESULTS_BLOCK + s[b:]

# 4) rating_text endi foydalanuvchi ID'sini oladi
for old, new in (("await m.answer(rating_text(), reply_markup=levels_keyboard())",
                  "await m.answer(rating_text(m.from_user.id), reply_markup=levels_keyboard())"),
                 ("await cb.message.answer(rating_text(), reply_markup=levels_keyboard())",
                  "await cb.message.answer(rating_text(cb.from_user.id), reply_markup=levels_keyboard())")):
    if old not in s:
        fail("reyting chaqiruvi topilmadi")
    s = s.replace(old, new, 1)

# 5) ovozni qabul qilish: bir vaqtda bitta tahlil, navbat, himoya
a = s.find("@router.message(F.voice)")
b = s.find("# ---------- RENDER UCHUN VEB-PORT")
if b < 0:
    b = s.find("from aiohttp import web")
if a < 0 or b < 0 or b < a:
    fail("on_voice bloki topilmadi")
VOICE_BLOCK = '''BUSY: set = set()                   # hozir tahlil qilinayotgan foydalanuvchilar
TRANSCRIBE_LOCK = asyncio.Lock()    # Whisper bir vaqtda bitta ovozni ishlaydi (qolganlari navbatda)
MAX_VOICE_SECONDS = 120             # juda uzun ovozlar xotirani to'ldirmasligi uchun


@router.message(F.voice)
async def on_voice(m: Message):
    uid = m.from_user.id
    cur = CURRENT.get(uid)
    if not cur:
        await m.answer("Avval matn tanlang: /start")
        return
    if m.voice.duration and m.voice.duration > MAX_VOICE_SECONDS:
        await m.answer(f"Ovoz juda uzun ({m.voice.duration} soniya). {MAX_VOICE_SECONDS} soniyadan qisqa yuboring.")
        return
    if uid in BUSY:
        await m.answer("Oldingi ovozingiz hali tahlil qilinyapti, biroz kuting.")
        return
    BUSY.add(uid)
    try:
        await process_voice(m, cur)
    finally:
        BUSY.discard(uid)


async def process_voice(m: Message, cur: dict):
    uid = m.from_user.id
    wait = await m.answer("⏳ Tahlil qilyapman...")
    t0 = time.perf_counter()
    try:
        buf = io.BytesIO()  # diskka yozmasdan, xotiraning o'zida ishlaymiz
        await m.bot.download(m.voice, destination=buf)
        buf.seek(0)
        if not whisper_ready.is_set():
            await wait.edit_text("⏳ Whisper modeli hali yuklanmoqda, biroz kuting...")
            await whisper_ready.wait()
        if whisper is None:
            await wait.edit_text(
                "Whisper modeli yuklanmadi (internet bilan muammo bo'lishi mumkin). "
                f"Birozdan keyin qayta urinib ko'ring.\\nSabab: {whisper_error}"
            )
            return
        if TRANSCRIBE_LOCK.locked():
            await wait.edit_text("⏳ Boshqa ovozlar tahlil qilinyapti, navbatdasiz...")
        async with TRANSCRIBE_LOCK:
            heard = await asyncio.to_thread(transcribe, buf)
        msg, acc, hard = analyze(cur["text"], heard, time.perf_counter() - t0)

        prev = [r["acc"] for r in user_results(uid)]
        if prev and acc > max(prev):
            msg = "🏅 Yangi rekord!\\n\\n" + msg
        RESULTS.append({
            "ts": int(time.time()), "uid": uid, "name": m.from_user.first_name or "Noma'lum",
            "level": cur["level"], "title": cur["title"], "acc": acc,
        })
        save_results()

        b = InlineKeyboardBuilder()
        b.button(text="🔁 Boshqa matn", callback_data=f"lvl:{cur['level']}")
        b.button(text="🏆 Reyting", callback_data="rating")
        b.adjust(2)
        await wait.edit_text(msg, reply_markup=b.as_markup())  # asosiy tahlil darrov chiqadi
    except Exception as e:
        logging.exception("Tahlilda xato")
        await wait.edit_text(f"Xato yuz berdi: {e}")
        return

    # ikkinchi xabar: xato so'zlarning o'qilishi va tushuntirishi
    if hard:
        try:
            help_msg = await m.answer("⏳ Xato so'zlar tushuntirilmoqda...")
            infos, ai_error = await get_word_info([w for w, _, _ in hard])
            await help_msg.edit_text(format_word_help(hard, infos, ai_error))
        except Exception:
            logging.exception("So'zlar tahlilida xato")


'''
s = s[:a] + VOICE_BLOCK + s[b:]

# 6) tekshiruvlar va saqlash
if re.search(r"\d{8,10}:AA[\w-]{30,}", s) or re.search(r"AIza[\w-]{20,}", s):
    fail("kod ichida token yoki kalit bor")
p.write_text(s, encoding="utf-8")
try:
    py_compile.compile("bot.py", doraise=True)
except py_compile.PyCompileError as e:
    print("XATO: kod sintaksisida muammo:", e.msg.strip())
    sys.exit(1)
print("TAYYOR: bot endi hamma foydalanuvchi uchun ishlaydi.")