import aiosqlite


class Database:
    def __init__(self, db_path="tasks.db"):
        self.db_path = db_path

    async def create_table(self):
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute("""
                CREATE TABLE IF NOT EXISTS tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER,
                    text TEXT,
                    done INTEGER DEFAULT 0
                )
            """)

            await db.execute("""
                CREATE TABLE IF NOT EXISTS reminders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER,
                    task_id INTEGER,
                    remind_time TEXT,
                    is_recurring INTEGER
                )
            """)

            await db.commit()

    async def add_task(self, user_id, text):
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                "INSERT INTO tasks (user_id, text) VALUES (?, ?)",
                (user_id, text)
            )
            await db.commit()

    async def get_tasks(self, user_id):
        async with aiosqlite.connect(self.db_path) as db:
            async with db.execute(
                    "SELECT id, text, done FROM tasks WHERE user_id=?",
                    (user_id,)
            ) as cursor:
                return await cursor.fetchall()

    async def get_task_by_id(self, task_id):
        async with aiosqlite.connect(self.db_path) as db:
            async with db.execute(
                    "SELECT text FROM tasks WHERE id=?",
                    (task_id,)
            ) as cursor:
                row = await cursor.fetchone()
                return row[0] if row else None

    async def update_task(self, task_id, new_text):
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                "UPDATE tasks SET text=?, done=0 WHERE id=?",
                (new_text, task_id)
            )
            await db.commit()

    async def done_task(self, task_id):
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                "UPDATE tasks SET done=1 WHERE id=?",
                (task_id,)
            )
            await db.commit()

    async def delete_task(self, task_id):
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                "DELETE FROM tasks WHERE id=?",
                (task_id,)
            )
            await db.commit()

    # 🔍 SEARCH
    async def search_tasks(self, user_id, keyword):
        async with aiosqlite.connect(self.db_path) as db:
            async with db.execute(
                    "SELECT id, text FROM tasks WHERE user_id=? AND text LIKE ?",
                    (user_id, f"%{keyword}%")
            ) as cursor:
                return await cursor.fetchall()

    # ⏰ REMINDER SAVE
    async def add_reminder(self, user_id, task_id, time, is_recurring):
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                "INSERT INTO reminders (user_id, task_id, remind_time, is_recurring) VALUES (?, ?, ?, ?)",
                (user_id, task_id, str(time), int(is_recurring))
            )
            await db.commit()

    async def get_all_reminders(self):
        async with aiosqlite.connect(self.db_path) as db:
            async with db.execute("SELECT * FROM reminders") as cursor:
                return await cursor.fetchall()


    async def get_task_full(self, task_id):
        async with aiosqlite.connect(self.db_path) as db:
            async with db.execute(
                    "SELECT id, text, done FROM tasks WHERE id=?",
                    (task_id,)
            ) as cursor:
                return await cursor.fetchone()