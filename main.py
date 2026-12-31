import json
import os
import re
import secrets
from typing import Optional

import http
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from database import get_conn, hash_password, init_db

app = FastAPI(title="KrushiConnect API", version="3.0.0")
init_db()

STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()


# ----------------- Schemas -----------------
class RegisterRequest(BaseModel):
    full_name: str
    phone: str
    password: str
    role: str
    district: str
    taluka: Optional[str] = ""
    farmer_id: Optional[str] = None
    shop_name: Optional[str] = None
    shop_license_no: Optional[str] = None
    specialization: Optional[str] = None
    qualification: Optional[str] = None
    council_reg_no: Optional[str] = None


class LoginRequest(BaseModel):
    phone: str
    password: str
    role: str


class ProductCreateRequest(BaseModel):
    name: str
    category: str
    target_keywords: str
    price: float
    unit: str
    stock: int = 50
    description: str = ""


class OrderRequest(BaseModel):
    product_id: int
    quantity: int = 1


class ProblemRequest(BaseModel):
    crop_name: str
    description: str
    severity: Optional[str] = "medium"


class BuyerPostRequest(BaseModel):
    company_name: str
    contact_name: str
    phone: str
    crop_needed: str
    offer_price_per_quintal: float
    quantity_needed_quintal: float
    district: str


class ChatRequest(BaseModel):
    message: str
    language: str = "en"


# ----------------- Helpers -----------------
def get_current_user(authorization: Optional[str]):
    if not authorization:
        return None
    token = authorization.replace("Bearer ", "").strip()
    conn = get_conn()
    try:
        row = conn.execute("""
            SELECT u.id, u.full_name, u.phone, u.role, u.district, u.taluka,
                   u.farmer_id, u.shop_name, u.shop_license_no, u.specialization,
                   u.qualification, u.council_reg_no, u.verification_status
            FROM sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token = ?
        """, (token,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def require_user(authorization: Optional[str]):
    user = get_current_user(authorization)
    if not user:
        raise HTTPException(401, "Login required.")
    return user


# ----------------- Root -----------------
@app.get("/")
def serve_home():
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))


# ----------------- Live Stats -----------------
@app.get("/api/stats")
def get_stats():
    conn = get_conn()
    try:
        specialists = conn.execute("SELECT COUNT(*) FROM users WHERE role='specialist' AND verification_status='verified'").fetchone()[0]
        products = conn.execute("SELECT COUNT(*) FROM products").fetchone()[0]
        crops = conn.execute("SELECT COUNT(DISTINCT crop) FROM bazar_bhav").fetchone()[0]
        buyers = conn.execute("SELECT COUNT(*) FROM buyers").fetchone()[0]
        orders = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
        return {
            "specialists": specialists,
            "products": products,
            "crops": crops,
            "buyers": buyers,
            "orders": orders,
        }
    finally:
        conn.close()


# ----------------- Live Weather (Open-Meteo, No Key Required) -----------------
@app.get("/api/weather")
async def get_weather(lat: float = 19.9615, lon: float = 79.2961, city: str = "Chandrapur"):
    url = f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}&current=temperature_2m,relative_humidity_2m,wind_speed_10m,precipitation&timezone=Asia%2FKolkata"
    try:
        async with http.AsyncClient(timeout=8.0) as client:
            r = await client.get(url)
            r.raise_for_status()
            data = r.json().get("current", {})
            return {
                "city": city,
                "temperature": data.get("temperature_2m"),
                "humidity": data.get("relative_humidity_2m"),
                "wind_kmh": data.get("wind_speed_10m"),
                "rain_mm": data.get("precipitation"),
                "live": True,
            }
    except Exception:
        return {"city": city, "temperature": None, "humidity": None, "wind_kmh": None, "rain_mm": None, "live": False}


# ----------------- Auth -----------------
@app.post("/api/auth/register")
def register(req: RegisterRequest):
    role = req.role.lower().strip()
    if role not in ("kisan", "kendra", "specialist"):
        raise HTTPException(400, "Invalid role.")

    status = "verified"
    fid = req.farmer_id.strip().upper() if req.farmer_id else None
    lic = req.shop_license_no.strip().upper() if req.shop_license_no else None
    reg = req.council_reg_no.strip().upper() if req.council_reg_no else None

    if role == "kisan" and (not fid or not re.match(r"^FM-[A-Z]{2}-\d{5,8}$", fid)):
        raise HTTPException(400, "Invalid Farmer ID format. Use e.g. FM-MH-12345.")
    if role == "kendra" and (not req.shop_name or not lic or not re.match(r"^[A-Z]{2}-KR-\d{4,8}$", lic)):
        raise HTTPException(400, "Provide Shop Name and valid License No. (e.g. MH-KR-44210).")
    if role == "specialist":
        if not req.specialization or not req.qualification or not reg or not re.match(r"^AGRI-SPEC-\d{4,6}$", reg):
            raise HTTPException(400, "Provide Qualification, Specialization, and Council Reg No. (e.g. AGRI-SPEC-1024).")
        status = "pending"

    conn = get_conn()
    try:
        conn.execute("""
            INSERT INTO users (
                full_name, phone, password_hash, role, district, taluka,
                farmer_id, shop_name, shop_license_no, specialization,
                qualification, council_reg_no, verification_status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            req.full_name.strip(), req.phone.strip(), hash_password(req.password),
            role, req.district.strip(), req.taluka.strip(),
            fid, req.shop_name, lic, req.specialization,
            req.qualification, reg, status
        ))
        conn.commit()
        msg = "Registered and verified successfully." if status == "verified" else "Registered! Specialist account is pending admin verification."
        return {"ok": True, "verification_status": status, "message": msg}
    except Exception as e:
        raise HTTPException(400, f"Registration failed: {e}")
    finally:
        conn.close()


@app.post("/api/auth/login")
def login(req: LoginRequest):
    conn = get_conn()
    try:
        user = conn.execute(
            "SELECT * FROM users WHERE phone = ? AND role = ? AND password_hash = ?",
            (req.phone.strip(), req.role.lower().strip(), hash_password(req.password))
        ).fetchone()
        if not user:
            raise HTTPException(401, "Invalid phone number, role, or password.")
        token = secrets.token_hex(24)
        conn.execute("INSERT INTO sessions (token, user_id, role) VALUES (?, ?, ?)", (token, user["id"], user["role"]))
        conn.commit()
        return {
            "token": token,
            "user": {
                "id": user["id"], "full_name": user["full_name"], "phone": user["phone"],
                "role": user["role"], "district": user["district"],
                "verification_status": user["verification_status"]
            }
        }
    finally:
        conn.close()


@app.post("/api/auth/logout")
def logout(authorization: Optional[str] = Header(None)):
    if authorization:
        token = authorization.replace("Bearer ", "").strip()
        conn = get_conn()
        try:
            conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
            conn.commit()
        finally:
            conn.close()
    return {"ok": True}


# ----------------- Products & Orders -----------------
@app.get("/api/products")
def list_products(category: Optional[str] = None):
    conn = get_conn()
    try:
        if category and category != "all":
            rows = conn.execute("SELECT * FROM products WHERE category = ? ORDER BY id DESC", (category,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM products ORDER BY id DESC").fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


@app.post("/api/products")
def add_product(req: ProductCreateRequest, authorization: Optional[str] = Header(None)):
    user = require_user(authorization)
    if user["role"] not in ("kendra", "admin"):
        raise HTTPException(403, "Only verified Krushi Kendra owners or Admins can add products.")
    conn = get_conn()
    try:
        conn.execute("""
            INSERT INTO products (kendra_id, name, category, target_keywords, price, unit, stock, description)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (user["id"], req.name.strip(), req.category, req.target_keywords.strip(), req.price, req.unit.strip(), req.stock, req.description.strip()))
        conn.commit()
        return {"ok": True, "message": "Product added to Krushi Kendra catalog."}
    finally:
        conn.close()


@app.post("/api/orders")
def place_order(req: OrderRequest, authorization: Optional[str] = Header(None)):
    user = require_user(authorization)
    conn = get_conn()
    try:
        prod = conn.execute("SELECT * FROM products WHERE id = ?", (req.product_id,)).fetchone()
        if not prod:
            raise HTTPException(404, "Product not found.")
        if prod["stock"] < req.quantity:
            raise HTTPException(400, "Insufficient stock.")
        total = prod["price"] * req.quantity
        conn.execute(
            "INSERT INTO orders (farmer_id, product_id, quantity, total_price) VALUES (?, ?, ?, ?)",
            (user["id"], prod["id"], req.quantity, total)
        )
        conn.execute("UPDATE products SET stock = stock - ? WHERE id = ?", (req.quantity, prod["id"]))
        conn.commit()
        return {"ok": True, "message": f"Ordered {req.quantity} x {prod['name']} (₹{total:.0f})."}
    finally:
        conn.close()


@app.get("/api/orders/mine")
def my_orders(authorization: Optional[str] = Header(None)):
    user = require_user(authorization)
    conn = get_conn()
    try:
        rows = conn.execute("""
            SELECT o.id, p.name AS product_name, o.quantity, o.total_price, o.status, o.created_at
            FROM orders o
            JOIN products p ON p.id = o.product_id
            WHERE o.farmer_id = ?
            ORDER BY o.id DESC
        """, (user["id"],)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


# ----------------- Problem Solver -----------------
@app.post("/api/problems/analyze")
def analyze_problem(req: ProblemRequest, authorization: Optional[str] = Header(None)):
    user = get_current_user(authorization)
    words = set(re.findall(r"[a-z]+", f"{req.crop_name} {req.description}".lower()))
    conn = get_conn()
    try:
        specialists = conn.execute(
            "SELECT id, full_name, specialization, qualification, district, phone, council_reg_no FROM users WHERE role='specialist' AND verification_status='verified'"
        ).fetchall()
        best_spec = None
        best_score = -1
        for s in specialists:
            score = len(words.intersection(set(re.findall(r"[a-z]+", (s["specialization"] or "").lower()))))
            if score > best_score:
                best_score = score
                best_spec = dict(s)

        products = conn.execute("SELECT * FROM products").fetchall()
        davai, equip = [], []
        for p in products:
            kw = set(k.strip().lower() for k in p["target_keywords"].split(","))
            score = len(words.intersection(kw))
            if score > 0:
                item = dict(p)
                item["match_score"] = score
                (davai if p["category"] == "fawarani_davai" else equip).append(item)

        davai.sort(key=lambda x: x["match_score"], reverse=True)
        equip.sort(key=lambda x: x["match_score"], reverse=True)
        if not davai:
            davai = [dict(r) for r in conn.execute("SELECT * FROM products WHERE category='fawarani_davai' LIMIT 2").fetchall()]
        if not equip:
            equip = [dict(r) for r in conn.execute("SELECT * FROM products WHERE category='equipment' LIMIT 2").fetchall()]

        conn.execute("""
            INSERT INTO problems (farmer_id, crop_name, description, severity, suggested_specialist_id, suggested_products)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            user["id"] if user else None, req.crop_name, req.description, req.severity,
            best_spec["id"] if best_spec else None,
            json.dumps([d["name"] for d in davai[:3]] + [e["name"] for e in equip[:2]])
        ))
        conn.commit()
        return {
            "crop": req.crop_name,
            "specialist": best_spec,
            "recommended_davai": davai[:3],
            "recommended_equipment": equip[:2],
            "advice": f"For {req.crop_name} ({req.severity} severity), apply recommended spray in the early morning or late evening. Consult {best_spec['full_name']} if symptoms continue after 4 days."
        }
    finally:
        conn.close()


# ----------------- Bazar Bhav -----------------
@app.get("/api/bazar-bhav")
def get_bazar_bhav(crop: Optional[str] = None):
    conn = get_conn()
    try:
        if crop and crop != "all":
            rows = conn.execute("SELECT * FROM bazar_bhav WHERE lower(crop) = lower(?) ORDER BY modal_price DESC", (crop,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM bazar_bhav ORDER BY crop ASC, modal_price DESC").fetchall()
        data = [dict(r) for r in rows]
        best = {}
        for r in data:
            if r["crop"] not in best or r["modal_price"] > best[r["crop"]]["modal_price"]:
                best[r["crop"]] = r
        return {"rates": data, "best_markets": list(best.values())}
    finally:
        conn.close()


# ----------------- Buyers -----------------
@app.get("/api/buyers")
def list_buyers():
    conn = get_conn()
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM buyers ORDER BY id DESC").fetchall()]
    finally:
        conn.close()


@app.post("/api/buyers")
def add_buyer(req: BuyerPostRequest):
    conn = get_conn()
    try:
        conn.execute("""
            INSERT INTO buyers (company_name, contact_name, phone, crop_needed, offer_price_per_quintal, quantity_needed_quintal, district, verified)
            VALUES (?, ?, ?, ?, ?, ?, ?, 1)
        """, (req.company_name, req.contact_name, req.phone, req.crop_needed, req.offer_price_per_quintal, req.quantity_needed_quintal, req.district))
        conn.commit()
        return {"ok": True, "message": "Buyer listing published."}
    finally:
        conn.close()


# ----------------- AI Chatbot (Live Gemini if GEMINI_API_KEY is set, else DB-powered) -----------------
@app.post("/api/chatbot")
def kisan_chatbot(req: ChatRequest):
    if GEMINI_API_KEY:
        try:
            from google import genai
            client = genai.Client(api_key=GEMINI_API_KEY)
            prompt = f"You are KrushiConnect Kisan Assistant. Reply concisely in language code '{req.language}'. Question: {req.message}"
            resp = client.models.generate_content(model="gemini-2.5-flash", contents=prompt)
            return {"reply": resp.text, "source": "gemini"}
        except Exception:
            pass

    q = req.message.lower()
    conn = get_conn()
    try:
        if any(w in q for w in ("bhav", "price", "market", "sell", "mandi")):
            best = conn.execute("SELECT crop, mandi_name, modal_price FROM bazar_bhav ORDER BY modal_price DESC LIMIT 3").fetchall()
            summary = ", ".join([f"{b['crop']} ₹{b['modal_price']:.0f} at {b['mandi_name']}" for b in best])
            return {"reply": f"Top mandi prices in database: {summary}. Visit Bazar Bhav to compare all mandis.", "source": "db"}
        if any(w in q for w in ("spray", "davai", "pest", "worm", "yellow", "leaf", "disease")):
            return {"reply": "Open the 'Problem Solver' tab and enter your crop and symptoms. It automatically matches a verified Krushi Specialist, fawarani davai, and equipment.", "source": "db"}
        if any(w in q for w in ("buyer", "trader", "sell crop")):
            buyers = conn.execute("SELECT company_name, crop_needed, offer_price_per_quintal FROM buyers LIMIT 3").fetchall()
            summary = ", ".join([f"{b['company_name']} ({b['crop_needed']} ₹{b['offer_price_per_quintal']:.0f}/qtl)" for b in buyers])
            return {"reply": f"Active buyers: {summary}. Open the Produce Buyers tab for phone numbers.", "source": "db"}
        return {"reply": "Ask me about Bazar Bhav, crop spraying (fawarani davai), verified Krushi Specialists, or produce buyers.", "source": "db"}
    finally:
        conn.close()
from datetime import date

DATA_GOV_API_KEY = os.environ.get("DATA_GOV_API_KEY", "").strip()
# Resource ID for "Current Daily Price of Various Commodities from Various Markets (Mandi)"
AGMARKNET_RESOURCE_ID = "9ef84268-d588-465a-a308-a864a43d0070"


class BhavUpdateRequest(BaseModel):
    crop: str
    mandi_name: str
    district: str
    min_price: float
    max_price: float
    modal_price: float


@app.post("/api/bazar-bhav/sync")
async def sync_live_bazar_bhav(state: str = "Maharashtra"):
    if not DATA_GOV_API_KEY:
        raise HTTPException(
            400,
            "DATA_GOV_API_KEY is not set. Register for a free key on data.gov.in and set $env:DATA_GOV_API_KEY."
        )

    url = f"https://api.data.gov.in/resource/{AGMARKNET_RESOURCE_ID}"
    params = {
        "api-key": DATA_GOV_API_KEY,
        "format": "json",
        "limit": 100,
        "filters[state]": state,
    }

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            r = await client.get(url, params=params)
            r.raise_for_status()
            records = r.json().get("records", [])
    except Exception as e:
        raise HTTPException(502, f"Failed to fetch live mandi prices: {e}")

    if not records:
        return {"ok": False, "message": "No live records returned today."}

    conn = get_conn()
    try:
        today_str = str(date.today())
        updated = 0
        for rec in records:
            crop = (rec.get("commodity") or "").strip()
            mandi = (rec.get("market") or "").strip()
            district = (rec.get("district") or "").strip()
            if not crop or not mandi:
                continue
            try:
                min_p = float(rec.get("min_price") or 0)
                max_p = float(rec.get("max_price") or 0)
                modal_p = float(rec.get("modal_price") or 0)
            except ValueError:
                continue

            existing = conn.execute(
                "SELECT id FROM bazar_bhav WHERE lower(crop)=lower(?) AND lower(mandi_name)=lower(?)",
                (crop, mandi),
            ).fetchone()
            if existing:
                conn.execute("""
                    UPDATE bazar_bhav
                    SET district=?, min_price=?, max_price=?, modal_price=?, updated_date=?
                    WHERE id=?
                """, (district, min_p, max_p, modal_p, today_str, existing["id"]))
            else:
                conn.execute("""
                    INSERT INTO bazar_bhav (crop, mandi_name, district, min_price, max_price, modal_price, updated_date)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                """, (crop, mandi, district, min_p, max_p, modal_p, today_str))
            updated += 1
        conn.commit()
        return {"ok": True, "updated": updated, "date": today_str}
    finally:
        conn.close()


@app.post("/api/bazar-bhav")
def update_bazar_bhav_manual(req: BhavUpdateRequest, authorization: Optional[str] = Header(None)):
    user = require_user(authorization)
    if user["role"] != "admin":
        raise HTTPException(403, "Only Admins can manually update Bazar Bhav.")
    conn = get_conn()
    try:
        today_str = str(date.today())
        conn.execute("""
            INSERT INTO bazar_bhav (crop, mandi_name, district, min_price, max_price, modal_price, updated_date)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (req.crop.strip(), req.mandi_name.strip(), req.district.strip(), req.min_price, req.max_price, req.modal_price, today_str))
        conn.commit()
        return {"ok": True, "message": "Bazar Bhav rate added.", "date": today_str}
    finally:
        conn.close()
