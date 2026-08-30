import os
from datetime import datetime
from fastapi import FastAPI, Request, HTTPException, Query
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
import asyncpg

app = FastAPI(title="OwnTracks Receiver")

# We mount the static directory to serve the frontend
import pathlib
static_path = pathlib.Path(__file__).parent / "static"
static_path.mkdir(exist_ok=True)
app.mount("/static", StaticFiles(directory=static_path), name="static")

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://owntracks_user:owntracks_password@localhost:5432/owntracks")

import asyncio

@app.on_event("startup")
async def startup():
    print("Starting up... Attempting to connect to database:", DATABASE_URL)
    # Wait for the database to become ready (retry mechanism)
    max_retries = 10
    for i in range(max_retries):
        try:
            print(f"Connection attempt {i+1}...")
            app.state.pool = await asyncpg.create_pool(DATABASE_URL, command_timeout=10)
            print("Successfully connected to the database!")
            break
        except Exception as e:
            if i == max_retries - 1:
                print(f"Could not connect to database after {max_retries} retries.")
                raise e
            print(f"Database not ready yet ({e}), retrying in 3 seconds... ({i+1}/{max_retries})")
            await asyncio.sleep(3)
    
    print("Initializing database tables...")
    # Initialize database automatically
    try:
        async with app.state.pool.acquire() as connection:
            await connection.execute('''
                CREATE TABLE IF NOT EXISTS locations (
                id SERIAL PRIMARY KEY,
                device_id VARCHAR(255) NOT NULL,
                timestamp TIMESTAMP WITH TIME ZONE NOT NULL,
                geom GEOMETRY(Point, 4326) NOT NULL,
                lat DOUBLE PRECISION NOT NULL,
                lon DOUBLE PRECISION NOT NULL,
                battery_level INTEGER,
                created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
            );

            CREATE INDEX IF NOT EXISTS idx_locations_geom ON locations USING GIST (geom);
            CREATE INDEX IF NOT EXISTS idx_locations_device_id ON locations (device_id);
            CREATE INDEX IF NOT EXISTS idx_locations_timestamp ON locations (timestamp);
        ''')
        print("Database tables initialized successfully!")
    except Exception as e:
        print(f"Error initializing database tables: {e}")

@app.on_event("shutdown")
async def shutdown():
    await app.state.pool.close()

@app.post("/api/location")
async def receive_location(request: Request):
    try:
        # OwnTracks sends JSON arrays or single objects
        # We parse it dynamically
        data = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON")

    # If it's a list, process each element, otherwise just the object
    items = data if isinstance(data, list) else [data]

    inserted = 0
    async with app.state.pool.acquire() as connection:
        for item in items:
            if item.get("_type") == "location":
                lat = item.get("lat")
                lon = item.get("lon")
                tst = item.get("tst")  # Unix timestamp
                tid = item.get("tid", "unknown")
                batt = item.get("batt")

                if lat is None or lon is None or tst is None:
                    continue

                dt = datetime.fromtimestamp(tst)

                # Insert into PostGIS
                # ST_SetSRID(ST_MakePoint(lon, lat), 4326) creates the geometry
                await connection.execute('''
                    INSERT INTO locations (device_id, timestamp, geom, lat, lon, battery_level)
                    VALUES ($1, $2, ST_SetSRID(ST_MakePoint($3, $4), 4326), $4, $3, $5)
                ''', tid, dt, lon, lat, batt)
                inserted += 1

    return {"status": "ok", "inserted": inserted}

@app.get("/api/locations")
async def get_locations(
    west: float | None = Query(default=None, ge=-180, le=180),
    south: float | None = Query(default=None, ge=-90, le=90),
    east: float | None = Query(default=None, ge=-180, le=180),
    north: float | None = Query(default=None, ge=-90, le=90),
    zoom: float = Query(default=6, ge=0, le=22),
    overview: bool = False,
):
    """Return all locations as map-appropriate, weighted grid cells.

    Sending every historical point eventually overwhelms the browser.  Each
    response therefore represents every matching location by an aggregated
    cell whose `weight` is the number of locations in that cell.  The grid
    becomes finer as the user zooms in.
    """
    bounds = (west, south, east, north)
    if not overview and any(value is None for value in bounds):
        raise HTTPException(
            status_code=400,
            detail="west, south, east and north are required unless overview=true",
        )
    if not overview and (west >= east or south >= north):
        raise HTTPException(status_code=400, detail="Invalid map bounds")

    grid_size = (
        0.25 if zoom <= 5 else
        0.08 if zoom <= 7 else
        0.02 if zoom <= 9 else
        0.005 if zoom <= 11 else
        0.001 if zoom <= 13 else
        0.0002 if zoom <= 15 else
        0.00005
    )

    if overview:
        where_clause = ""
        parameters = [grid_size]
    else:
        # The PostGIS bounding-box operator lets the existing GIST index
        # narrow the query before the coordinates are grouped.
        where_clause = "WHERE geom && ST_MakeEnvelope($1, $2, $3, $4, 4326)"
        parameters = [west, south, east, north, grid_size]

    query = f'''
        SELECT
            FLOOR(lat / ${len(parameters)}) * ${len(parameters)} + ${len(parameters)} / 2 AS lat,
            FLOOR(lon / ${len(parameters)}) * ${len(parameters)} + ${len(parameters)} / 2 AS lon,
            COUNT(*)::integer AS weight
        FROM locations
        {where_clause}
        GROUP BY 1, 2
    '''

    async with app.state.pool.acquire() as connection:
        rows = await connection.fetch(query, *parameters)
        points = [[row["lat"], row["lon"], row["weight"]] for row in rows]
    return {"points": points, "aggregated": True, "grid_size": grid_size}

@app.get("/api/clients")
async def get_clients():
    # Returns the list of distinct device_ids that have sent data in the last 24 hours
    async with app.state.pool.acquire() as connection:
        rows = await connection.fetch('''
            SELECT device_id, MAX(timestamp) as last_seen 
            FROM locations 
            WHERE timestamp >= NOW() - INTERVAL '24 hours'
            GROUP BY device_id
        ''')
        clients = [{"device_id": row['device_id'], "last_seen": row['last_seen'].isoformat()} for row in rows]
    return {"clients": clients, "count": len(clients)}

@app.get("/api/log")
async def get_log():
    # Returns the last 100 received locations for the UI log
    async with app.state.pool.acquire() as connection:
        rows = await connection.fetch('''
            SELECT device_id, timestamp, lat, lon, battery_level 
            FROM locations 
            ORDER BY timestamp DESC 
            LIMIT 100
        ''')
        logs = [{
            "device_id": row['device_id'], 
            "timestamp": row['timestamp'].isoformat(),
            "lat": round(row['lat'], 6),
            "lon": round(row['lon'], 6),
            "batt": row['battery_level']
        } for row in rows]
    return {"logs": logs}

@app.get("/")
async def root():
    # Redirect or simply serve the index.html
    html_file = static_path / "index.html"
    if html_file.exists():
        return HTMLResponse(content=html_file.read_text(), status_code=200)
    return HTMLResponse("<h1>Frontend not found</h1>", status_code=404)
