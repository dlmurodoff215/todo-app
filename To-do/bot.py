import asyncio
import logging
import os
import sys
import re
from datetime import datetime, timedelta

from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from dotenv import load_dotenv


from db import Database

load_dotenv()
API_TOKEN = os.getenv("API_TOKEN")
dp = Dispatcher()
db = Database()
scheduler = AsyncIOScheduler(timezone='Asia/Tashkent')


class TaskStates(StatesGroup):
    waiting_for_reminder_time = State()
    waiting_for_edit_text = State()


# --- O'ZBEKCHA VAQTNI TAHLIL QILUVCHI ALGORITM ---
def parse_uzbek_time(text):
    text = text.lower().strip()
    now = datetime.now()

    # 1. Takrorlanuvchi: "har kuni 12:23"
    if "har kuni" in text:
        match = re.search(r'(\d{1,2})[.:](\d{2})', text)
        if match:
            return "cron", {"hour": int(match.group(1)), "minute": int(match.group(2))}

    # 2. Nisbiy vaqt: "1 soatu 2 minut 3 sekunt"
    hours = re.search(r'(\d+)\s*soat', text)
    minutes = re.search(r'(\d+)\s*(?:minut|daqiqa|m)', text)
    seconds = re.search(r'(\d+)\s*(?:sekund|soniya|s)', text)
    days = re.search(r'(\d+)\s*kun', text)

    if hours or minutes or seconds or days:
        td = timedelta(
            hours=int(hours.group(1)) if hours else 0,
            minutes=int(minutes.group(1)) if minutes else 0,
            seconds=int(seconds.group(1)) if seconds else 0,
            days=int(days.group(1)) if days else 0
        )
        return "date", now + td

    # 3. Oylar bilan yozilgan aniq sana: "20-mart soat 8:41"
    months = {
        "yanvar": 1, "fevral": 2, "mart": 3, "aprel": 4, "may": 5, "iyun": 6,
        "iyul": 7, "avgust": 8, "sentyabr": 9, "oktyabr": 10, "noyabr": 11, "dekabr": 12
    }
    for m_name, m_num in months.items():
        if m_name in text:
            day_match = re.search(rf'(\d{{1,2}})\s*-?\s*{m_name}', text)
            time_match = re.search(r'(\d{1,2})[.:](\d{2})', text)

            if day_match and time_match:
                try:
                    dt = datetime(now.year, m_num, int(day_match.group(1)), int(time_match.group(1)),
                                  int(time_match.group(2)))
                    if dt < now: dt = dt.replace(year=now.year + 1)
                    return "date", dt
                except ValueError:
                    return None, None

    # 4. Raqamli sana format: "20.03 08:41"
    match = re.search(r'(\d{1,2})[.-](\d{1,2})(?:[.-](\d{2,4}))?\s+(?:soat\s+)?(\d{1,2})[.:](\d{2})', text)
    if match:
        day, month, year, hour, minute = match.groups()
        year = int(year) if year else now.year
        if year < 100: year += 2000
        try:
            dt = datetime(year, int(month), int(day), int(hour), int(minute))
            if dt < now: dt = dt.replace(year=year + 1)
            return "date", dt
        except ValueError:
            pass

    return None, None


# --- YORDAMCHI FUNKSIYALAR ---
async def send_reminder(chat_id, task_text, is_recurring=False):
    prefix = "🔄 <b>KUNDALIK ESLATMA:</b>" if is_recurring else "🔔 <b>ESLATMA:</b>"
    await bot.send_message(chat_id, f"{prefix}\n\n📌 {task_text}", parse_mode="HTML")


async def get_list_markup(user_id):
    tasks = await db.get_tasks(user_id)
    if not tasks: return None, "<b>📭 Ro'yxat bo'sh.</b>"
    builder = InlineKeyboardBuilder()
    for index, t in enumerate(tasks, 1):
        status = "✅" if t[2] else "❌"
        builder.row(types.InlineKeyboardButton(text=f"{index}. {t[1]} {status}", callback_data=f"view_{t[0]}_{index}"))
    return builder.as_markup(), "<b>📝 Vazifalaringiz:</b>"


# --- HANDLERS (START & ADD) ---
@dp.message(Command("start"))
async def start_handler(message: types.Message):
    text = (
        "👋 <b>Salom!</b>\n\n"
        "📌 Vazifalaringizni boshqaring:\n"
        "➕ Qo‘shish\n"
        "📋 Ko‘rish\n"
        "⏰ Eslatma\n\n"
        "🚀 Boshlash uchun tanlang:"
    )

    kb = InlineKeyboardBuilder()
    kb.row(
        types.InlineKeyboardButton(text="➕ Qo‘shish", callback_data="quick_add"),
        types.InlineKeyboardButton(text="📋 Ro‘yxat", callback_data="quick_list")
    )
    kb.row(
        types.InlineKeyboardButton(text="🔍 Qidirish", callback_data="quick_search")
    )

    await message.answer(text, reply_markup=kb.as_markup(), parse_mode="HTML")



@dp.message(Command("add"))
async def add_handler(message: types.Message):
    task_text = message.text.replace("/add", "").strip()
    if not task_text: return await message.answer("⚠️ Vazifa matnini yozing.")
    await db.add_task(message.from_user.id, task_text)
    await message.answer(f"✅ Qo'shildi: <b>{task_text}</b>", parse_mode="HTML")

@dp.callback_query(F.data == "quick_add")
async def quick_add(callback: types.CallbackQuery):
    await callback.message.answer("✍️ Vazifani yozing:\n\nMasalan:\n<code>/add Sport qilish</code>", parse_mode="HTML")


@dp.message(Command("list"))
async def list_handler(message: types.Message):
    markup, text = await get_list_markup(message.from_user.id)

    kb = InlineKeyboardBuilder()
    kb.row(
        types.InlineKeyboardButton(text="➕ Qo‘shish", callback_data="quick_add"),
        types.InlineKeyboardButton(text="🔄 Yangilash", callback_data="refresh_list")
    )

    await message.answer(
        text if markup else "📭 <b>Ro‘yxat bo‘sh</b>",
        reply_markup=markup if markup else kb.as_markup(),
        parse_mode="HTML"
    )

# --- MENYU VA AMALLAR ---
@dp.callback_query(F.data.startswith("view_"))
async def view_handler(callback: types.CallbackQuery):
    _, db_id, v_index = callback.data.split("_")

    task = await db.get_task_full(db_id)
    if not task:
        return await callback.answer("❌ Task topilmadi", show_alert=True)

    _, text, done = task

    builder = InlineKeyboardBuilder()

    # 🔥 Agar done bo'lmasa — ko'rsat
    if not done:
        builder.row(
            types.InlineKeyboardButton(text="✅ Bajarildi", callback_data=f"done_{db_id}")
        )

    # qolgan tugmalar doim chiqadi
    builder.row(
        types.InlineKeyboardButton(text="✏️ Tahrir", callback_data=f"edit_{db_id}"),
        types.InlineKeyboardButton(text="⏰ Eslatma", callback_data=f"remind_set_{db_id}")
    )

    builder.row(
        types.InlineKeyboardButton(text="🗑 O'chirish", callback_data=f"del_{db_id}")
    )

    builder.row(
        types.InlineKeyboardButton(text="⬅️ Orqaga", callback_data="back_list")
    )

    status = "✅ Bajarilgan" if done else "❌ Bajarilmagan"

    await callback.message.edit_text(
        f"<b>📍 Vazifa №{v_index}</b>\n\n📌 {text}\n\nHolati: {status}",
        reply_markup=builder.as_markup(),
        parse_mode="HTML"
    )


# --- 1. TAHRIRLASH (EDIT) LOGIKASI ---
@dp.callback_query(F.data.startswith("edit_"))
async def edit_callback(callback: types.CallbackQuery, state: FSMContext):
    db_id = callback.data.split("_")[1]
    await state.update_data(edit_task_id=db_id)
    await state.set_state(TaskStates.waiting_for_edit_text)

    cancel_kb = InlineKeyboardBuilder()
    cancel_kb.add(types.InlineKeyboardButton(text="❌ Bekor qilish", callback_data="cancel_action"))

    await callback.message.edit_text("✏️ <b>Yangi matnni yuboring:</b>", reply_markup=cancel_kb.as_markup(),
                                     parse_mode="HTML")


@dp.message(TaskStates.waiting_for_edit_text)
async def process_edit_text(message: types.Message, state: FSMContext):
    data = await state.get_data()
    db_id = data.get("edit_task_id")
    new_text = message.text.strip()

    await db.update_task(db_id, new_text)  # Tahrirlaydi va done=0 qiladi
    await state.clear()

    await message.answer(f"✅ Tahrirlandi: <b>{new_text}</b>", parse_mode="HTML")
    markup, text = await get_list_markup(message.from_user.id)
    await message.answer(text, reply_markup=markup, parse_mode="HTML")


# --- 2. ESLATMA (REMIND) LOGIKASI ---
@dp.callback_query(F.data.startswith("remind_set_"))
async def remind_init(callback: types.CallbackQuery, state: FSMContext):
    db_id = callback.data.split("_")[2]
    await state.update_data(remind_task_id=db_id)
    await state.set_state(TaskStates.waiting_for_reminder_time)

    cancel_kb = InlineKeyboardBuilder()
    cancel_kb.add(types.InlineKeyboardButton(text="❌ Bekor qilish", callback_data="cancel_action"))

    msg = (
        "⏰ <b>Vaqtni erkin formatda yuboring:</b>\n\n"
        "<i>Masalan:</i>\n"
        "• <code>1 soatu 2 minut</code>\n"
        "• <code>20-mart soat 8:41</code>\n"
        "• <code>har kuni 12:23</code>"
    )
    await callback.message.edit_text(msg, reply_markup=cancel_kb.as_markup(), parse_mode="HTML")



@dp.callback_query(F.data == "quick_list")
async def quick_list(callback: types.CallbackQuery):
    markup, text = await get_list_markup(callback.from_user.id)
    await callback.message.answer(text, reply_markup=markup, parse_mode="HTML")



@dp.callback_query(F.data == "refresh_list")
async def refresh_list(callback: types.CallbackQuery):
    markup, text = await get_list_markup(callback.from_user.id)
    await callback.message.edit_text(text, reply_markup=markup, parse_mode="HTML")




@dp.message(TaskStates.waiting_for_reminder_time)
async def process_reminder_time(message: types.Message, state: FSMContext):
    data = await state.get_data()
    db_id = data.get("remind_task_id")
    task_text = await db.get_task_by_id(db_id)

    if not task_text:
        await state.clear()
        return await message.answer("❌ Vazifa bazadan topilmadi.")

    trigger_type, trigger_value = parse_uzbek_time(message.text)

    if trigger_type == "cron":
        scheduler.add_job(send_reminder, "cron", hour=trigger_value["hour"], minute=trigger_value["minute"],
                          args=[message.from_user.id, task_text, True])
        await message.answer(
            f"🔄 <b>Har kuni soat {trigger_value['hour']:02d}:{trigger_value['minute']:02d} da</b> eslataman.",
            parse_mode="HTML")
        await state.clear()
    elif trigger_type == "date":
        scheduler.add_job(send_reminder, "date", run_date=trigger_value, args=[message.from_user.id, task_text, False])
        fmt_time = trigger_value.strftime("%d.%m.%Y %H:%M:%S")
        await message.answer(f"🔔 Eslatma o'rnatildi: <b>{fmt_time}</b>", parse_mode="HTML")
        await state.clear()
    else:
        await message.answer("❓ Kechirasiz, vaqtni tushuna olmadim. Iltimos, namunalardan biridek yozib ko'ring.",
                             parse_mode="HTML")


# --- 3. BOSHQA AMALLAR (DONE, DEL, CANCEL, BACK) ---
@dp.callback_query(F.data == "cancel_action")
async def cancel_action(callback: types.CallbackQuery, state: FSMContext):
    await state.clear()
    markup, text = await get_list_markup(callback.from_user.id)
    await callback.message.edit_text(text, reply_markup=markup, parse_mode="HTML")


@dp.callback_query(F.data.startswith("done_"))
async def done_callback(callback: types.CallbackQuery):
    db_id = callback.data.split("_")[1]
    await db.done_task(db_id)
    markup, text = await get_list_markup(callback.from_user.id)
    await callback.message.edit_text(text, reply_markup=markup, parse_mode="HTML")


@dp.callback_query(F.data.startswith("del_"))
async def del_callback(callback: types.CallbackQuery):
    db_id = callback.data.split("_")[1]
    await db.delete_task(db_id)
    markup, text = await get_list_markup(callback.from_user.id)
    await callback.message.edit_text(text, reply_markup=markup, parse_mode="HTML")


@dp.callback_query(F.data == "back_list")
async def back_list(callback: types.CallbackQuery):
    markup, text = await get_list_markup(callback.from_user.id)
    await callback.message.edit_text(text, reply_markup=markup, parse_mode="HTML")









@dp.message(Command("help"))
async def help_handler(message: types.Message):
    text = (
        "📖 <b>Yordam bo‘limi</b>\n\n"
        "📌 <b>Asosiy buyruqlar:</b>\n"
        "• /add - yangi vazifa\n"
        "• /list - ro‘yxat\n"
        "• /search - qidirish\n\n"
        "⏰ <b>Eslatma qo‘yish:</b>\n"
        "• 1 soat\n"
        "• 20-mart 12:30\n"
        "• har kuni 09:00\n\n"
        "💡 Bot orqali barcha vazifalarni boshqarishingiz mumkin."
    )

    kb = InlineKeyboardBuilder()

    kb.row(
        types.InlineKeyboardButton(text="📋 Ro‘yxat", callback_data="quick_list"),
        types.InlineKeyboardButton(text="➕ Qo‘shish", callback_data="quick_add")
    )

    kb.row(
        types.InlineKeyboardButton(text="🔍 Qidirish", callback_data="quick_search")
    )

    await message.answer(text, reply_markup=kb.as_markup(), parse_mode="HTML")




@dp.message(Command("search"))
async def search_handler(message: types.Message):
    keyword = message.text.replace("/search", "").strip()

    if not keyword:
        return await message.answer(
            "🔍 <b>Qidiruv uchun so‘z yozing</b>\n\nMasalan:\n<code>/search kitob</code>",
            parse_mode="HTML"
        )

    tasks = await db.search_tasks(message.from_user.id, keyword)

    if not tasks:
        return await message.answer("❌ Hech narsa topilmadi")

    builder = InlineKeyboardBuilder()

    for i, t in enumerate(tasks, 1):
        builder.row(
            types.InlineKeyboardButton(
                text=f"{i}. {t[1]}",
                callback_data=f"view_{t[0]}_{i}"
            )
        )

    builder.row(
        types.InlineKeyboardButton(text="⬅️ Orqaga", callback_data="back_list")
    )

    await message.answer(
        f"🔍 <b>Natijalar ({len(tasks)} ta):</b>",
        reply_markup=builder.as_markup(),
        parse_mode="HTML"
    )



@dp.callback_query(F.data == "quick_search")
async def quick_search(callback: types.CallbackQuery):
    await callback.message.answer("🔍 Qidirish uchun yozing:\n\nMasalan:\n<code>/search kitob</code>", parse_mode="HTML")


# --- RUN ---
async def main():
    await db.create_table()
    scheduler.start()
    logging.basicConfig(level=logging.INFO, stream=sys.stdout)
    await dp.start_polling(bot)


    async def load_reminders():
        reminders = await db.get_all_reminders()

        for r in reminders:
            _, user_id, task_id, time, is_recurring = r
            task_text = await db.get_task_by_id(task_id)

            if not task_text:
                continue

            if is_recurring:
                hour, minute = map(int, time.split(":"))
                scheduler.add_job(
                    send_reminder,
                    "cron",
                    hour=hour,
                    minute=minute,
                    args=[user_id, task_text, True]
                )

    await load_reminders()


if __name__ == "__main__":
    asyncio.run(main())