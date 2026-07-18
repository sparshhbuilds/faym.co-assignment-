from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base

DATABASE_URL = "sqlite:///./payout_system.db"

# need check_same_thread for sqlite + fastapi threading
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    """yields a db session, auto-closes when done"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
