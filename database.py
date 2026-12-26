import os
from typing import List, Optional
from sqlalchemy import create_engine, Column, Integer, String
from sqlalchemy.orm import sessionmaker
from sqlalchemy.ext.declarative import declarative_base
from config import DB_PATH, logger

Base = declarative_base()

class StoredFile(Base):
    __tablename__ = 'stored_files'
    id = Column(Integer, primary_key=True)
    chat_id = Column(Integer, nullable=False)
    topic_id = Column(Integer, nullable=False)
    message_id = Column(Integer, nullable=False)
    file_id = Column(String, nullable=False)
    caption = Column(String, nullable=True)
    mime_type = Column(String, nullable=False)
    file_type = Column(String, nullable=False)
    telegram_link = Column(String, nullable=True)

# Инициализация движка БД
os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
engine = create_engine(f"sqlite:///{DB_PATH}")
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

def init_db():
    Base.metadata.create_all(bind=engine)
    logger.info(f"✅ База данных инициализирована: {DB_PATH}")

def db_save_file(chat_id: int, topic_id: int, message_id: int, file_id: str, mime_type: str, caption: Optional[str] = None, telegram_link: Optional[str] = None) -> int:
    with SessionLocal() as session:
        file_type = 'Бирка с комментарием' if caption else 'Документ УПД'
        new_file = StoredFile(
            chat_id=chat_id,
            topic_id=topic_id,
            message_id=message_id,
            file_id=file_id,
            mime_type=mime_type,
            caption=caption,
            file_type=file_type,
            telegram_link=telegram_link
        )
        session.add(new_file)
        session.commit()
        return session.query(StoredFile).filter_by(chat_id=chat_id, topic_id=topic_id).count()

def db_get_files(chat_id: int, topic_id: int) -> List[StoredFile]:
    with SessionLocal() as session:
        return session.query(StoredFile).filter_by(chat_id=chat_id, topic_id=topic_id).all()

def db_delete_files(chat_id: int, topic_id: int) -> int:
    with SessionLocal() as session:
        count = session.query(StoredFile).filter_by(chat_id=chat_id, topic_id=topic_id).delete()
        session.commit()
        return count
