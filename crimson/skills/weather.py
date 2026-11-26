"""Weather from Open-Meteo (free, no API key). Default place: WEATHER_PLACE in .env."""
import httpx

from .. import config

CODES = {0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "overcast", 45: "foggy", 48: "foggy",
         51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 56: "freezing drizzle", 57: "freezing drizzle",
         61: "light rain", 63: "rain", 65: "heavy rain", 66: "freezing rain", 67: "freezing rain",
         71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains", 80: "light showers", 81: "showers",
         82: "heavy showers", 85: "snow showers", 86: "heavy snow showers", 95: "thunderstorms",
         96: "thunderstorms with hail", 99: "thunderstorms with hail"}


def weather(place="", day="today"):
    place = place or config.get("WEATHER_PLACE")
    if not place:
        return "No place given and WEATHER_PLACE isn't set in .env. Ask the user which city."
    with httpx.Client(timeout=10) as http:
        geo = http.get("https://geocoding-api.open-meteo.com/v1/search",
                       params={"name": place, "count": 1, "language": "en"}).json().get("results")
        if not geo:
            return f"Couldn't find a place called {place}."
        g = geo[0]
        units = config.get("WEATHER_UNITS") or ("fahrenheit" if g.get("country_code") == "US" else "celsius")
        f = http.get("https://api.open-meteo.com/v1/forecast", params={
            "latitude": g["latitude"], "longitude": g["longitude"], "timezone": "auto", "forecast_days": 3,
            "temperature_unit": units, "wind_speed_unit": "mph" if units == "fahrenheit" else "kmh",
            "current": "temperature_2m,apparent_temperature,weather_code,wind_speed_10m",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
        }).json()
    deg = "°F" if units == "fahrenheit" else "°C"
    where = ", ".join(x for x in (g.get("name"), g.get("admin1"), g.get("country")) if x)
    d = f["daily"]
    idx = {"today": 0, "tomorrow": 1}.get(str(day).lower(), 0)
    daily = (f"{d['time'][idx]}: {CODES.get(d['weather_code'][idx], 'mixed')}, high {d['temperature_2m_max'][idx]}{deg}, "
             f"low {d['temperature_2m_min'][idx]}{deg}, {d['precipitation_probability_max'][idx]}% chance of rain")
    if idx == 0:
        c = f["current"]
        return (f"{where} now: {c['temperature_2m']}{deg} (feels like {c['apparent_temperature']}{deg}), "
                f"{CODES.get(c['weather_code'], 'mixed')}, wind {c['wind_speed_10m']}. Today {daily}.")
    return f"{where} {daily}."


TOOLS = {"weather": ('current weather or forecast. args: {"place": "city (optional, defaults to home)", '
                     '"day": "today or tomorrow"}', weather)}
