"""Monitoring models for environmental sensor data.

Defines:
- Sensor: represents a physical sensor device.
- SensorReading: timestamped measurement from a Sensor.
"""

from datetime import datetime
from enum import Enum

from sqlalchemy import Column, DateTime, Enum as SQLEnum, Float, ForeignKey, Integer, String
from sqlalchemy.orm import relationship

from app.core.database import Base


class SensorType(str, Enum):
    TEMPERATURE = "temperature"
    GAS = "gas"
    DUST = "dust"
    HUMIDITY = "humidity"
    PRESSURE = "pressure"
    # Extend with additional types as needed


class Sensor(Base):
    __tablename__ = "sensors"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False, unique=True, index=True)
    type = Column(SQLEnum(SensorType), nullable=False)
    location = Column(String, nullable=True)
    unit = Column(String, nullable=False)

    # Relationship to readings
    readings = relationship("SensorReading", back_populates="sensor", cascade="all, delete-orphan")

    def __repr__(self) -> str:
        return f"<Sensor id={self.id} name={self.name} type={self.type}>"


class SensorReading(Base):
    __tablename__ = "sensor_readings"

    id = Column(Integer, primary_key=True, index=True)
    sensor_id = Column(Integer, ForeignKey("sensors.id", ondelete="CASCADE"), nullable=False, index=True)
    timestamp = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)
    value = Column(Float, nullable=False)

    sensor = relationship("Sensor", back_populates="readings")

    def __repr__(self) -> str:
        return f"<SensorReading id={self.id} sensor_id={self.sensor_id} value={self.value} time={self.timestamp}>"
