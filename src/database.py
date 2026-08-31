from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import get_settings

settings = get_settings()

# 1. Tạo engine kết nối đến cơ sở dữ liệu PostgreSQL
engine = create_engine(settings.postgres_url, pool_pre_ping=True)

# 2. Tạo SessionLocal class để tạo các phiên làm việc với cơ sở dữ liệu
SessionLocal = sessionmaker(autoflush=False, bind=engine, expire_on_commit=False)

# 3. Tạo Base class để các model kế thừa
class Base(DeclarativeBase):
    pass

# 4. Tạo hàm get_db để tạo và quản lý các phiên làm việc với cơ sở dữ liệu
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()