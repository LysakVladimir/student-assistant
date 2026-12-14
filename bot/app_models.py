from datetime import datetime
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy import Integer, BigInteger, String, Boolean, DateTime, ForeignKey, Text, UniqueConstraint, Float
class Base(DeclarativeBase): pass
class User(Base):
    __tablename__="users"
    id: Mapped[int]=mapped_column(Integer, primary_key=True)
    telegram_id: Mapped[int]=mapped_column(BigInteger, unique=True, index=True)
    name: Mapped[str]=mapped_column(String(120), default="Студент")
    timezone: Mapped[str]=mapped_column(String(80), default="Europe/Moscow")
    home_address: Mapped[str]=mapped_column(String(255), default="")
    campus_name: Mapped[str]=mapped_column(String(255), default="Вуз")
    travel_minutes: Mapped[int]=mapped_column(Integer, default=35)
    prep_minutes: Mapped[int]=mapped_column(Integer, default=20)
    buffer_minutes: Mapped[int]=mapped_column(Integer, default=10)
    weather_buffer_minutes: Mapped[int]=mapped_column(Integer, default=10, server_default="10")
    travel_mode: Mapped[str]=mapped_column(String(30), default="public_transport")
    first_notification_time: Mapped[str]=mapped_column(String(5), default="07:00", server_default="07:00")
    evening_reminder_time: Mapped[str]=mapped_column(String(5), default="20:00", server_default="20:00")
    min_window_minutes: Mapped[int]=mapped_column(Integer, default=40, server_default="40")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
class EstimatedRoute(Base):
    __tablename__ = "estimated_routes"
    __table_args__ = (UniqueConstraint("user_id", "campus_key", name="uq_estimated_route_user_campus"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    campus_key: Mapped[str] = mapped_column(String(40))
    minutes: Mapped[int] = mapped_column(Integer)
    home_lat: Mapped[float] = mapped_column(Float)
    home_lon: Mapped[float] = mapped_column(Float)
    address: Mapped[str] = mapped_column(String(255))
    travel_mode: Mapped[str] = mapped_column(String(30))
    provider: Mapped[str] = mapped_column(String(30), default="Geoapify")
    calculated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

class Lesson(Base):
    __tablename__="lessons"
    id: Mapped[int]=mapped_column(Integer, primary_key=True)
    user_id: Mapped[int]=mapped_column(ForeignKey("users.id"), index=True)
    subject: Mapped[str]=mapped_column(String(180))
    lesson_type: Mapped[str]=mapped_column(String(40), default="lecture")
    weekday: Mapped[int]=mapped_column(Integer)
    start_time: Mapped[str]=mapped_column(String(5))
    end_time: Mapped[str]=mapped_column(String(5))
    room: Mapped[str]=mapped_column(String(80), default="")
    campus: Mapped[str]=mapped_column(String(180), default="")
    teacher: Mapped[str]=mapped_column(String(180), default="", server_default="")
    week_parity: Mapped[str]=mapped_column(String(10), default="both")
    notes: Mapped[str]=mapped_column(Text, default="")
    active: Mapped[bool]=mapped_column(Boolean, default=True)
    manually_edited: Mapped[bool]=mapped_column(Boolean, default=False, server_default="0")
class BagRule(Base):
    __tablename__="bag_rules"
    id: Mapped[int]=mapped_column(Integer, primary_key=True)
    user_id: Mapped[int]=mapped_column(ForeignKey("users.id"), index=True)
    match_type: Mapped[str]=mapped_column(String(40), default="always")
    match_value: Mapped[str]=mapped_column(String(180), default="")
    items: Mapped[str]=mapped_column(Text)
    enabled: Mapped[bool]=mapped_column(Boolean, default=True)

class TelegramChat(Base):
    __tablename__="telegram_chats"
    id: Mapped[int]=mapped_column(Integer, primary_key=True)
    telegram_chat_id: Mapped[int]=mapped_column(BigInteger, unique=True, index=True)
    title: Mapped[str]=mapped_column(String(255), default="")
    chat_type: Mapped[str]=mapped_column(String(30), default="group")
    bot_active: Mapped[bool]=mapped_column(Boolean, default=True)
    analysis_enabled: Mapped[bool]=mapped_column(Boolean, default=False, index=True)
    interactive_enabled: Mapped[bool]=mapped_column(Boolean, default=False)
    notice_sent: Mapped[bool]=mapped_column(Boolean, default=False)
    created_at: Mapped[datetime]=mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime]=mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

class ChatAccess(Base):
    __tablename__="chat_access"
    __table_args__=(UniqueConstraint("user_id","chat_id",name="uq_chat_access_user_chat"),)
    id: Mapped[int]=mapped_column(Integer, primary_key=True)
    user_id: Mapped[int]=mapped_column(ForeignKey("users.id"), index=True)
    chat_id: Mapped[int]=mapped_column(ForeignKey("telegram_chats.id"), index=True)
    role: Mapped[str]=mapped_column(String(30), default="member")
    enabled: Mapped[bool]=mapped_column(Boolean, default=True)
    custom_rules: Mapped[str]=mapped_column(Text, default="")
    digest_mode: Mapped[str]=mapped_column(String(30), default="off")
    digest_hour: Mapped[int]=mapped_column(Integer, default=20)
    created_at: Mapped[datetime]=mapped_column(DateTime, default=datetime.utcnow)

class AgentNotification(Base):
    __tablename__="agent_notifications"
    id: Mapped[int]=mapped_column(Integer, primary_key=True)
    user_id: Mapped[int]=mapped_column(ForeignKey("users.id"), index=True)
    dedupe_key: Mapped[str]=mapped_column(String(255), unique=True, index=True)
    kind: Mapped[str]=mapped_column(String(30))
    content: Mapped[str]=mapped_column(Text, default="")
    sent_at: Mapped[datetime | None]=mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime]=mapped_column(DateTime, default=datetime.utcnow)
