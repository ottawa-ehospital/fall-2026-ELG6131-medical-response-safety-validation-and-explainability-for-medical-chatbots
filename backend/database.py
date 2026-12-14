import uuid
from sqlalchemy import Column, Integer, String, create_engine, text
from sqlalchemy.orm import declarative_base, sessionmaker

DATABASE_URL = "sqlite:///./ehealth_app.db"

engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


class User(Base):
    __tablename__ = "users"

    user_id = Column(
        String, primary_key=True, default=lambda: str(uuid.uuid4())
    )
    username = Column(String, unique=True, index=True)
    password_hash = Column(String)
    role = Column(String)  # 'patient' or 'surgeon'
    first_name = Column(String)
    last_name = Column(String)

    # Security questions and corresponding hashed answers
    security_q1 = Column(String)
    security_a1_hash = Column(String)

    security_q2 = Column(String)
    security_a2_hash = Column(String)

    security_q3 = Column(String)
    security_a3_hash = Column(String)


class PatientProfile(Base):
    __tablename__ = "patient_profiles"

    pseudo_id = Column(
        String, primary_key=True, default=lambda: f"PAT-{uuid.uuid4().hex[:8].upper()}"
    )
    user_id = Column(String, index=True)  # Connection to User table
    phone_number = Column(String, index=True, nullable=True)

    # Medication-relevant medical baseline
    age = Column(Integer, nullable=True)
    sex = Column(String, nullable=True)
    allergies = Column(String, nullable=True)
    chronic_conditions = Column(String, nullable=True)
    current_medications = Column(String, nullable=True)


Base.metadata.create_all(bind=engine)

# if the patient_profiles table exists, check if the phone_number column exists; if not, add it
with engine.begin() as conn:
    cols = [row[1] for row in conn.execute(text("PRAGMA table_info(patient_profiles)"))]
    if "phone_number" not in cols:
        conn.execute(text("ALTER TABLE patient_profiles ADD COLUMN phone_number VARCHAR"))


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()