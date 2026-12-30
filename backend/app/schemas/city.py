from pydantic import BaseModel


class City(BaseModel):
    name: str
    state: str
    country: str
    latitude: float
    longitude: float
    timezone: str
