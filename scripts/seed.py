"""Demo data (brief §12). Entirely fictional: no real businesses or people.

Usage:  python -m scripts.seed            (refuses if the database already has users)
        python -m scripts.seed --force    (wipes every table first; local/dev only)
"""

import random
import sys
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy import func, select, text

from app.auth.hashing import hash_password
from app.db import Base, SessionLocal
from app.models import (
    Badge, Booking, BusinessProfile, Certificate, CodeVisit, Collaboration, ContentPost, CreatorCode,
    Deliverable, Earning, Event, FestivalEdition, Follow, Gig, GigApplication, GuardianConsent, Message,
    MessageThread, Order, PassportHolder, PortfolioItem, Product, Rating, Stall, Stamp, StampTier,
    StorySession, StudentProfile, User, VolunteerSignup,
)
from app.services import qr
from app.services.attribution import REF_ALPHABET, make_code_string
from app.services.common import DUBAI, dubai_today, money, now_utc

R = random.Random(2026)
PASSWORD = "demo1234"
PW_HASH = hash_password(PASSWORD)
NOW = now_utc()
TODAY = dubai_today()



def _gig_deliverables(title: str) -> list[dict]:
    t = title.lower()
    if "tiktok" in t:
        return [{"type": "video", "count": 3, "platform": "tiktok"}]
    if "photo" in t:
        return [{"type": "photo_set", "count": 1, "platform": "instagram"}, {"type": "story", "count": 3, "platform": "snapchat"}]
    if "voiceover" in t:
        return [{"type": "video", "count": 1, "platform": "youtube"}]
    return [{"type": "reel", "count": 2, "platform": "instagram"}]


def _gig_skills(title: str) -> list[str]:
    t = title.lower()
    if "photo" in t:
        return ["photography", "copywriting_ar"]
    if "voiceover" in t:
        return ["voiceover", "editing"]
    return ["video", "editing"]

def at(d: date, hour: int = 10, minute: int = 0) -> datetime:
    return datetime.combine(d, time(hour, minute), tzinfo=DUBAI).astimezone(UTC)


def rand_between(start: datetime, end: datetime) -> datetime:
    span = (end - start).total_seconds()
    return start + timedelta(seconds=R.uniform(0, max(span, 1)))


def years_ago(n: int, extra_days: int = 0) -> date:
    return date(TODAY.year - n, TODAY.month, min(TODAY.day, 28)) - timedelta(days=extra_days)


def user(db, email, role, status="active", phone=None, lang="en") -> User:
    u = User(email=email, password_hash=PW_HASH, role=role, status=status, phone=phone, preferred_lang=lang)
    db.add(u)
    db.flush()
    return u


WEEK = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def hours(split: bool = False, closed: tuple[str, ...] = ("fri",)):
    slot = [{"open": "08:00", "close": "12:00"}, {"open": "16:00", "close": "21:00"}] if split \
        else [{"open": "09:00", "close": "18:00"}]
    return {d: ([] if d in closed else slot) for d in WEEK}


BUSINESSES = [
    # email, name_en, name_ar, category, area, lat, lng, welcomes, hours, products
    ("farm@rawi.test", "Nakheel Al Waha Farm", "مزرعة نخيل الواحة", "date_grower", "liwa", 23.1185, 53.7702, True,
     hours(split=True), [("Khalas dates 1kg", "تمر خلاص ١ كغ", 45, "box"), ("Fresh rutab 500g", "رطب طازج ٥٠٠ غ", 30, "box"),
                         ("Date syrup", "دبس التمر", 25, "bottle"), ("Stuffed dates gift box", "علبة تمر محشي", 85, "box")]),
    ("biz02@rawi.test", "Bait Al Sadu Workshop", "بيت السدو", "crafts", "madinat_zayed", 23.6870, 53.7046, True,
     hours(), [("Sadu coaster set", "طقم قواعد سدو", 60, "set"), ("Woven wall hanging", "معلقة منسوجة", 220, "piece"),
               ("Sadu weaving class", "درس نسج السدو", 150, "person"), ("Mini loom kit", "عدة نول صغيرة", 120, "kit")]),
    ("biz03@rawi.test", "Umm Saif Kitchen", "مطبخ أم سيف", "food", "ghayathi", 23.8360, 52.8050, False,
     hours(split=True), [("Luqaimat box", "علبة لقيمات", 25, "box"), ("Chebab pancakes x6", "جباب ٦ قطع", 20, "pack"),
                         ("Harees family pot", "قدر هريس عائلي", 95, "pot"), ("Balaleet", "بلاليط", 30, "plate"),
                         ("Saffron tea mix", "خلطة شاي بالزعفران", 18, "bag")]),
    ("biz04@rawi.test", "Dune Trails Liwa", "دروب الكثبان ليوا", "tour_guide", "liwa", 23.0870, 53.6360, True,
     "by_appointment", [("Sunrise dune walk", "مشي الكثبان عند الشروق", 120, "person"),
                        ("Stargazing night", "ليلة مراقبة النجوم", 180, "person"), ("Private family tour", "جولة عائلية خاصة", 650, "group")]),
    ("biz05@rawi.test", "Sabkha Explorer Tours", "جولات مستكشف السبخة", "tour_guide", "ruwais", 24.1100, 52.7300, True,
     "by_appointment", [("Salt flats tour", "جولة السبخات", 140, "person"), ("Birdwatching morning", "صباح مراقبة الطيور", 110, "person"),
                        ("Photography trip", "رحلة تصوير", 200, "person")]),
    ("biz06@rawi.test", "Mirfa Pearl Experiences", "تجارب لؤلؤ المرفأ", "experience", "mirfa", 24.0960, 53.4450, True,
     hours(closed=("fri", "sat")), [("Pearl diving story session", "جلسة حكاية الغوص", 90, "person"),
                                    ("Dhow model making", "صناعة نموذج المحمل", 130, "person"), ("Pearl opening", "فتح المحار", 75, "person")]),
    ("biz07@rawi.test", "Green Oasis Farm", "مزرعة الواحة الخضراء", "farm", "liwa", 23.1420, 53.8010, True,
     hours(), [("Seasonal vegetable box", "صندوق خضار موسمي", 55, "box"), ("Farm eggs x30", "بيض المزرعة ٣٠", 38, "tray"),
               ("Fresh herbs bundle", "حزمة أعشاب", 15, "bundle"), ("Goat cheese", "جبن الماعز", 42, "piece")]),
    ("biz08@rawi.test", "Sila Honey House", "بيت عسل السلع", "family_business", "sila", 24.0500, 51.7600, False,
     hours(), [("Sidr honey 500g", "عسل سدر ٥٠٠ غ", 160, "jar"), ("Samar honey 250g", "عسل سمر ٢٥٠ غ", 90, "jar"),
               ("Honey comb", "شهد", 120, "piece")]),
    ("biz09@rawi.test", "Delma Island Dates", "تمور جزيرة دلما", "date_grower", "delma", 24.5100, 52.3100, False,
     hours(split=True), [("Lulu dates 1kg", "تمر لولو ١ كغ", 40, "box"), ("Date paste", "معجون التمر", 22, "tub"),
                         ("Date & sesame bites", "قضمات التمر والسمسم", 28, "box")]),
    ("biz10@rawi.test", "Bin Rashid Camel Dairy", "ألبان إبل بن راشد", "farm", "liwa", 23.0600, 53.7200, True,
     hours(), [("Camel milk 1L", "حليب إبل ١ لتر", 18, "bottle"), ("Camel milk chocolate", "شوكولاتة حليب الإبل", 35, "bar"),
               ("Laban", "لبن", 12, "bottle"), ("Camel milk soap", "صابون حليب الإبل", 25, "bar")]),
    ("biz11@rawi.test", "Ghayathi Oven", "فرن غياثي", "food", "ghayathi", 23.8410, 52.8120, False,
     hours(split=True), [("Regag bread x5", "خبز رقاق ٥", 10, "pack"), ("Khameer bread", "خبز خمير", 8, "piece"),
                         ("Date maamoul x12", "معمول تمر ١٢", 45, "box"), ("Zaatar manakish", "مناقيش زعتر", 9, "piece")]),
    ("biz12@rawi.test", "Sand & Palm Pottery", "فخار الرمل والنخيل", "crafts", "mirfa", 24.1010, 53.4520, True,
     hours(), [("Clay incense burner", "مبخرة فخار", 70, "piece"), ("Pottery class", "درس فخار", 140, "person"),
               ("Water jug (jahla)", "جحلة", 95, "piece"), ("Palm frond basket", "سلة خوص", 55, "piece")]),
]

PENDING_BUSINESSES = [
    ("pending-biz1@rawi.test", "Bu Hasa Henna Studio", "استوديو حناء بوحصا", "other", "liwa", 23.40, 53.20),
    ("pending-biz2@rawi.test", "Mezairaa Falcon Gear", "مستلزمات صقور المزيرعة", "crafts", "liwa", 23.15, 53.79),
]

# email, name, age, level, institution, area, status, consent, skills, platforms
STUDENTS = [
    ("student@rawi.test", "Mariam Al Fahim", 20, "university", "Al Dhafra Higher College", "madinat_zayed", "active", None,
     ["video", "editing", "copywriting_en"], ["instagram", "tiktok"]),
    ("minor@rawi.test", "Sara Al Suwaidi", 16, "school", "Liwa Secondary School", "liwa", "active", "approved",
     ["photography", "copywriting_ar"], ["instagram", "snapchat"]),
    ("stu03@rawi.test", "Hamdan Al Ketbi", 17, "school", "Ghayathi School", "ghayathi", "active", "approved",
     ["video", "voiceover"], ["tiktok", "youtube"]),
    ("stu04@rawi.test", "Noura Al Ameri", 15, "school", "Ruwais Girls School", "ruwais", "active", "approved",
     ["design", "photography"], ["instagram"]),
    ("stu05@rawi.test", "Rashid Al Hameli", 17, "school", "Madinat Zayed School", "madinat_zayed", "active", "approved",
     ["video", "editing"], ["tiktok", "snapchat"]),
    ("stu06@rawi.test", "Aisha Al Marri", 16, "school", "Mirfa School", "mirfa", "active", "approved",
     ["copywriting_ar", "copywriting_en"], ["instagram", "x"]),
    ("stu07@rawi.test", "Saeed Al Mazrouei", 17, "school", "Sila School", "sila", "active", "approved",
     ["photography"], ["instagram"]),
    ("stu08@rawi.test", "Latifa Al Dhaheri", 14, "school", "Liwa Secondary School", "liwa", "pending", "pending",
     ["design"], ["instagram"]),
    ("stu09@rawi.test", "Omar Al Shamsi", 22, "university", "Ruwais Technical Institute", "ruwais", "active", None,
     ["video", "photography", "editing"], ["youtube", "instagram"]),
    ("stu10@rawi.test", "Hessa Al Kaabi", 21, "university", "Al Dhafra Higher College", "liwa", "active", None,
     ["copywriting_ar", "voiceover"], ["tiktok"]),
    ("stu11@rawi.test", "Majid Al Junaibi", 19, "university", "Al Dhafra Higher College", "ghayathi", "active", None,
     ["design", "editing"], ["instagram", "x"]),
    ("stu12@rawi.test", "Shamma Al Neyadi", 23, "university", "Western Region University", "mirfa", "active", None,
     ["photography", "copywriting_en"], ["instagram", "snapchat"]),
    ("stu13@rawi.test", "Yousef Al Hosani", 20, "university", "Western Region University", "sila", "active", None,
     ["video"], ["tiktok", "youtube"]),
    ("stu14@rawi.test", "Fatima Al Mansoori", 19, "university", "Al Dhafra Higher College", "liwa", "pending", None,
     ["video", "design"], ["instagram"]),
    ("stu15@rawi.test", "Khalid Al Rumaithi", 24, "university", "Ruwais Technical Institute", "ruwais", "pending", None,
     ["editing"], ["youtube"]),
]

TIERS = [("Visitor", "زائر", 1, 0), ("Explorer", "مستكشف", 5, 10), ("Friend of Liwa", "صديق ليوا", 10, 25),
         ("Rawi Ambassador", "سفير راوي", 20, 40)]


def dob_for(age: int) -> date:
    return years_ago(age, extra_days=R.randint(40, 300))


def wipe(db) -> None:
    tables = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
    db.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    db.commit()


def main() -> None:
    force = "--force" in sys.argv
    db = SessionLocal()
    try:
        if db.scalar(select(func.count()).select_from(User)):
            if not force:
                print("Database already has data. Re-run with --force to wipe and reseed (dev only).")
                sys.exit(1)
            wipe(db)
        seed(db)
        db.commit()
    finally:
        db.close()


def seed(db) -> None:
    # ---------------------------------------------------------------- organisers, editions, tiers
    org = user(db, "organiser@rawi.test", "organiser", phone="+971500000101")
    user(db, "organiser2@rawi.test", "organiser", phone="+971500000102", lang="ar")

    past_start = TODAY - timedelta(days=370)
    past = FestivalEdition(name="Liwa Festival", year=past_start.year, starts_on=past_start,
                           ends_on=past_start + timedelta(days=16), is_current=False)
    current = FestivalEdition(name="Liwa Festival", year=TODAY.year, starts_on=TODAY - timedelta(days=5),
                              ends_on=TODAY + timedelta(days=10), is_current=True)
    db.add_all([past, current])
    tiers = []
    for i, (en, ar, mn, disc) in enumerate(TIERS):
        t = StampTier(name_en=en, name_ar=ar, min_stamps=mn, discount_percent=Decimal(disc), sort_order=i,
                      perks_en=f"{disc}% off Rawi event bookings" if disc else "Welcome to the Rawi passport",
                      perks_ar=f"خصم {disc}٪ على حجوزات فعاليات راوي" if disc else "مرحبًا بك في جواز راوي")
        db.add(t)
        tiers.append(t)
    db.flush()

    # ---------------------------------------------------------------- businesses
    businesses: list[BusinessProfile] = []
    products: dict = {}
    for i, (email, name_en, name_ar, cat, area, lat, lng, welcomes, oh, prods) in enumerate(BUSINESSES):
        u = user(db, email, "business", phone=f"+9715011100{i:02d}")
        b = BusinessProfile(
            user_id=u.id, name_en=name_en, name_ar=name_ar, category=cat, area=area,
            story_en=f"{name_en} is a family business from {area.replace('_', ' ').title()} sharing local heritage.",
            story_ar=f"{name_ar} مشروع عائلي من منطقة الظفرة يشارك تراثنا المحلي.",
            address_text=f"{area.replace('_', ' ').title()}, Al Dhafra", lat=Decimal(str(lat)), lng=Decimal(str(lng)),
            opening_hours=oh, welcomes_visitors=welcomes, whatsapp_number=f"+9715022200{i:02d}",
            instagram_url=f"https://instagram.com/rawi_demo_{i:02d}", approved_by=org.id,
            approved_at=NOW - timedelta(days=400 - i),
        )
        db.add(b)
        db.flush()
        businesses.append(b)
        products[b.id] = []
        for j, (pen, par, price, unit) in enumerate(prods):
            p = Product(business_id=b.id, name_en=pen, name_ar=par, price_aed=Decimal(price), unit=unit,
                        description_en=f"{pen} from {name_en}.", description_ar=f"{par} من {name_ar}.",
                        is_available=not (j == len(prods) - 1 and i % 4 == 3), sort_order=j)
            db.add(p)
            products[b.id].append(p)
    for email, name_en, name_ar, cat, area, lat, lng in PENDING_BUSINESSES:
        u = user(db, email, "business", status="pending")
        db.add(BusinessProfile(user_id=u.id, name_en=name_en, name_ar=name_ar, category=cat, area=area,
                               lat=Decimal(str(lat)), lng=Decimal(str(lng)), opening_hours=hours(),
                               story_en="Waiting for approval.", whatsapp_number="+971503330000"))
    db.flush()

    # Stalls: every active business at the current edition; the first ten at the past one too.
    cur_stalls, past_stalls = [], []
    for i, b in enumerate(businesses):
        s = Stall(business_id=b.id, festival_edition_id=current.id, stall_label=f"{'ABC'[i % 3]}-{i + 1:02d}",
                  qr_secret=qr.new_secret())
        db.add(s)
        cur_stalls.append(s)
        if i < 10:
            ps = Stall(business_id=b.id, festival_edition_id=past.id, stall_label=f"P-{i + 1:02d}",
                       qr_secret=qr.new_secret(), is_active=False)
            db.add(ps)
            past_stalls.append(ps)
    db.flush()

    # ---------------------------------------------------------------- students
    students: dict[str, StudentProfile] = {}
    for i, (email, name, age, level, inst, area, status, consent, skills, platforms) in enumerate(STUDENTS):
        u = user(db, email, "student", status=status, phone=f"+9715044400{i:02d}", lang="ar" if i % 3 == 0 else "en")
        s = StudentProfile(
            user_id=u.id, full_name=name, date_of_birth=dob_for(age), education_level=level,
            institution_name=inst, grade_or_year=("Grade " + str(age - 5)) if level == "school" else f"Year {R.randint(1, 4)}",
            home_area=area, bio_en=f"I love telling stories about {area.replace('_', ' ').title()}.",
            bio_ar="أحب رواية قصص منطقتي.", skills=skills, platforms=platforms,
            languages=["ar", "en"], approved_by=org.id if status == "active" else None,
            approved_at=NOW - timedelta(days=R.randint(20, 200)) if status == "active" else None,
        )
        db.add(s)
        db.flush()
        students[email] = s
        if consent:
            db.add(GuardianConsent(
                student_id=s.id, guardian_name=f"{name.split(' ')[0]}'s parent", guardian_phone=f"+9715055500{i:02d}",
                guardian_email=f"guardian{i:02d}@example.test", relationship=R.choice(["mother", "father"]),
                status=consent, decided_at=NOW - timedelta(days=R.randint(30, 250)) if consent == "approved" else None,
                token_expires_at=NOW + timedelta(days=5) if consent == "pending" else None,
            ))
    db.flush()

    # ---------------------------------------------------------------- gigs & collaborations
    S = students
    B = businesses
    gig_specs = [
        # business idx, student email, gig status, collab status, title
        (0, "student@rawi.test", "completed", "approved", "Harvest season reels", "ريلز موسم الحصاد"),
        (1, "minor@rawi.test", "completed", "approved", "Sadu weaving photo story", "قصة مصورة عن السدو"),
        (2, "stu09@rawi.test", "filled", "submitted", "Luqaimat behind the scenes", "خلف كواليس اللقيمات"),
        (6, "stu03@rawi.test", "filled", "creating", "Farm-to-table TikTok", "من المزرعة إلى المائدة"),
        (3, "stu10@rawi.test", "filled", "story_session", "Dune trails voiceover", "تعليق صوتي لدروب الكثبان"),
        (7, "", "open", None, "Honey harvest photo set", "صور قطف العسل"),
        (9, "", "open", None, "Camel dairy explainer video", "فيديو تعريفي بألبان الإبل"),
        (11, "", "draft", None, "Pottery class promo", "إعلان درس الفخار"),
    ]
    collabs: list[tuple[Collaboration, Gig, StudentProfile, BusinessProfile]] = []
    codes: list[CreatorCode] = []
    for bi, semail, gstatus, cstatus, ten, tar in gig_specs:
        b = B[bi]
        g = Gig(business_id=b.id, title_en=ten, title_ar=tar, brief_en=f"Tell the story of {b.name_en}.",
                brief_ar=f"احكِ قصة {b.name_ar}.", deliverables=_gig_deliverables(ten),
                skills_needed=_gig_skills(ten), fee_aed=Decimal(R.choice([250, 300, 400, 500])),
                commission_percent=Decimal(R.choice([5, 8, 10, 12])), status=gstatus,
                deadline=NOW + timedelta(days=R.randint(10, 40)), requires_story_session=True)
        db.add(g)
        db.flush()
        if not semail:
            continue
        s = S[semail]
        db.add(GigApplication(gig_id=g.id, student_id=s.id, initiated_by=R.choice(["student", "business"]),
                              message="I would love to work on this!", status="accepted"))
        c = Collaboration(gig_id=g.id, business_id=b.id, student_id=s.id, status=cstatus,
                          approved_at=NOW - timedelta(days=R.randint(5, 60)) if cstatus == "approved" else None)
        db.add(c)
        db.flush()
        collabs.append((c, g, s, b))
        cc = CreatorCode(code=make_code_string(s, b), student_id=s.id, business_id=b.id, collaboration_id=c.id,
                         commission_percent=g.commission_percent)
        db.add(cc)
        codes.append(cc)
        thread = MessageThread(collaboration_id=c.id, business_user_id=b.user_id, student_user_id=s.user_id)
        db.add(thread)
        db.flush()
        db.add_all([
            Message(thread_id=thread.id, sender_user_id=b.user_id, body="Welcome aboard! When can you visit?"),
            Message(thread_id=thread.id, sender_user_id=s.user_id, body="Thank you! Saturday morning works for me."),
        ])

        if cstatus in ("approved", "submitted", "creating"):
            topics = R.sample(["farming", "dates", "water", "crafts", "family_history", "food"], 2)
            sess_time = NOW - timedelta(days=R.randint(20, 70))
            db.add(StorySession(collaboration_id=c.id, scheduled_at=sess_time, location_text=f"{b.name_en} shop front",
                                is_public_location=True, supervisor_name="Hamad (staff)", status="completed",
                                notes_en="Learned how the family has worked this land for three generations.",
                                notes_ar="تعلمت كيف عملت العائلة في هذه الأرض لثلاثة أجيال.", heritage_topics=topics,
                                student_submitted_at=sess_time + timedelta(days=1),
                                business_confirmed_at=sess_time + timedelta(days=1)))
            db.add(Badge(student_id=s.id, kind="storyteller_1", awarded_at=sess_time + timedelta(days=1)))
            for t in topics:
                db.add(Badge(student_id=s.id, kind=f"heritage_{t}", awarded_at=sess_time + timedelta(days=1)))
        elif cstatus == "story_session":
            db.add(StorySession(collaboration_id=c.id, scheduled_at=NOW + timedelta(days=3), location_text="Liwa Festival main gate",
                                is_public_location=True, supervisor_name=None))
        if cstatus in ("approved", "submitted"):
            for k in range(2):
                url = f"https://instagram.com/p/rawi-demo-{bi}-{k}"
                d = Deliverable(collaboration_id=c.id, platform="instagram", post_url=url,
                                caption=f"Visiting {b.name_en} #Rawi", status="approved" if cstatus == "approved" else "submitted")
                db.add(d)
                db.flush()
                if cstatus == "approved":
                    db.add(ContentPost(business_id=b.id, student_id=s.id, deliverable_id=d.id, platform="instagram",
                                       url=url, caption_en=d.caption, posted_at=c.approved_at))
                    db.add(PortfolioItem(student_id=s.id, title=g.title_en, url=url, platform="instagram",
                                         collaboration_id=c.id))
        if cstatus == "approved":
            db.add(Earning(student_id=s.id, collaboration_id=c.id, type="gig_fee", amount_aed=g.fee_aed,
                           status="paid" if bi == 0 else "owed", funding_source="committee" if bi == 0 else None,
                           paid_marked_by=org.id if bi == 0 else None, paid_at=NOW - timedelta(days=3) if bi == 0 else None,
                           note="Committee payout batch 1" if bi == 0 else None))
            db.add(Rating(collaboration_id=c.id, rater_user_id=b.user_id, ratee_user_id=s.user_id, stars=5,
                          comment="Great storytelling."))
            db.add(Rating(collaboration_id=c.id, rater_user_id=s.user_id, ratee_user_id=b.user_id, stars=5,
                          comment="Very welcoming family."))
            s.rating_avg, s.rating_count = Decimal("5.00"), 1
            b.rating_avg, b.rating_count = Decimal("5.00"), 1

    # Open gigs: pending applications and a business invitation.
    open_gigs = db.scalars(select(Gig).where(Gig.status == "open")).all()
    db.add(GigApplication(gig_id=open_gigs[0].id, student_id=S["stu12@rawi.test"].id, initiated_by="student",
                          message="I shoot food and nature photography.", status="pending"))
    db.add(GigApplication(gig_id=open_gigs[0].id, student_id=S["stu07@rawi.test"].id, initiated_by="student",
                          message="Honey is my family's trade too!", status="pending"))
    db.add(GigApplication(gig_id=open_gigs[1].id, student_id=S["stu13@rawi.test"].id, initiated_by="business",
                          message="We liked your TikTok work. Join us?", status="pending"))
    db.add(GigApplication(gig_id=open_gigs[1].id, student_id=S["student@rawi.test"].id, initiated_by="student",
                          message="I can script and edit this.", status="pending"))
    db.flush()

    # Code visits.
    for cc in codes:
        for _ in range(R.randint(8, 40)):
            db.add(CodeVisit(creator_code_id=cc.id, visited_at=rand_between(NOW - timedelta(days=120), NOW),
                             ua_hash=f"{R.getrandbits(128):032x}", ip_hash=f"{R.getrandbits(128):032x}"))

    # ---------------------------------------------------------------- visitors: holders, stamps, follows
    countries = ["AE"] * 6 + ["SA", "OM", "GB", "IN", "DE", "FR", "EG", "JO"]
    holders = [PassportHolder(display_name=f"Visitor {i + 1:03d}", home_country=R.choice(countries))
               for i in range(200)]
    db.add_all(holders)
    db.flush()

    stall_weights = [R.uniform(0.5, 3.0) for _ in businesses]  # popularity skew
    past_window = (at(past.starts_on, 9), at(past.ends_on, 22))
    cur_window = (at(current.starts_on, 9), min(NOW - timedelta(hours=1), at(current.ends_on, 22)))
    holder_past_stamped: list[PassportHolder] = []
    holder_cur_stamped: list[PassportHolder] = []

    def pick_stalls(pool, weights_for, n):
        chosen, available = [], list(pool)
        while available and len(chosen) < n:
            w = [weights_for(s) for s in available]
            s = R.choices(available, weights=w)[0]
            chosen.append(s)
            available.remove(s)
        return chosen

    biz_index = {b.id: i for i, b in enumerate(businesses)}
    for i, h in enumerate(holders):
        r = R.random()
        # Skewed so every level is represented (counts across both editions + events).
        target = R.randint(1, 4) if r < 0.45 else R.randint(5, 9) if r < 0.75 else R.randint(10, 19) if r < 0.93 else R.randint(20, 22)
        if i % 3 == 0:  # first-time visitors: current edition only
            n_past, n_cur = 0, min(len(cur_stalls), target)
        else:           # returning visitors: stamps in both editions
            n_past = min(len(past_stalls), R.randint(1, target))
            n_cur = min(len(cur_stalls), target - n_past)
            n_past = min(len(past_stalls), target - n_cur)
        stamped_biz = set()
        for s in pick_stalls(cur_stalls, lambda s: stall_weights[biz_index[s.business_id]], n_cur):
            ts = rand_between(*cur_window)
            db.add(Stamp(passport_holder_id=h.id, business_id=s.business_id, source="stall", stall_id=s.id,
                         festival_edition_id=current.id, stamped_at=ts))
            stamped_biz.add((s.business_id, ts))
        if n_past:
            holder_past_stamped.append(h)
        if n_cur:
            holder_cur_stamped.append(h)
        for s in pick_stalls(past_stalls, lambda s: stall_weights[biz_index[s.business_id]], n_past):
            ts = rand_between(*past_window)
            db.add(Stamp(passport_holder_id=h.id, business_id=s.business_id, source="stall", stall_id=s.id,
                         festival_edition_id=past.id, stamped_at=ts))
            stamped_biz.add((s.business_id, ts))
        followed = set()
        for bid, ts in sorted(stamped_biz, key=lambda x: x[1]):
            if bid not in followed and R.random() < 0.12:
                followed.add(bid)
                f = Follow(passport_holder_id=h.id, business_id=bid, source="stamp")
                f.created_at = ts
                db.add(f)
    db.flush()

    # ---------------------------------------------------------------- events
    def mk_event(bi, ten, tar, etype, interests, start, hours_long, status, price, slots, family=True,
                 min_age=None, gives_stamp=True):
        b = businesses[bi]
        e = Event(host_business_id=b.id, title_en=ten, title_ar=tar, description_en=f"{ten} with {b.name_en}.",
                  description_ar=f"{tar} مع {b.name_ar}.", type=etype, interests=interests, area=b.area,
                  location_text=b.address_text, lat=b.lat, lng=b.lng, starts_at=start,
                  ends_at=start + timedelta(hours=hours_long), duration_minutes=int(hours_long * 60),
                  capacity=R.choice([20, 30, 40]), base_price_aed=Decimal(price), family_friendly=family,
                  min_age=min_age, accessibility_notes_en="Sandy ground; limited wheelchair access.",
                  accessibility_notes_ar="أرض رملية؛ إمكانية محدودة للكراسي المتحركة.", gives_stamp=gives_stamp,
                  volunteer_slots=slots, status=status, approved_by=org.id if status in ("published", "completed") else None)
        db.add(e)
        db.flush()
        return e

    after_past = past.ends_on
    past_events = [
        mk_event(0, "Winter date-palm tour", "جولة النخيل الشتوية", "farm_visit", ["farms_food", "heritage"],
                 at(after_past + timedelta(days=45), 9), 3, "completed", 60, 3),
        mk_event(3, "Spring desert walk", "مشي الصحراء الربيعي", "tour", ["desert_nature", "adventure"],
                 at(after_past + timedelta(days=110), 16), 3, "completed", 120, 2, min_age=8),
        mk_event(0, "Summer rutab harvest day", "يوم حصاد الرطب الصيفي", "harvest", ["farms_food", "family"],
                 at(after_past + timedelta(days=210), 7), 4, "completed", 45, 4),
        mk_event(1, "Sadu weaving afternoon", "عصرية نسج السدو", "workshop", ["crafts", "heritage"],
                 at(after_past + timedelta(days=270), 15), 3, "completed", 80, 2),
    ]
    festival_event = mk_event(2, "Festival cooking demo", "عرض طبخ في المهرجان", "workshop", ["farms_food", "family"],
                              at(TODAY - timedelta(days=2), 17), 2, "completed", 30, 2)
    future_specs = [
        (0, "Festival week farm visit", "زيارة المزرعة في أسبوع المهرجان", "farm_visit", ["farms_food"], 4, 3, "published", 50, 3),
        (3, "Liwa sunrise dunes tour", "جولة شروق كثبان ليوا", "tour", ["desert_nature", "adventure"], 20, 3, "published", 150, 2),
        (4, "Salt flats birdwatching", "مراقبة الطيور في السبخة", "tour", ["desert_nature"], 45, 4, "published", 110, 2),
        (1, "Sadu weaving workshop", "ورشة نسج السدو", "workshop", ["crafts", "heritage"], 60, 3, "published", 90, 3),
        (11, "Pottery for families", "الفخار للعائلات", "workshop", ["crafts", "family"], 90, 2, "published", 70, 2),
        (5, "Pearl diving heritage evening", "أمسية تراث الغوص", "heritage_site", ["heritage"], 120, 3, "published", 95, 2),
        (0, "Summer rutab harvest day", "يوم حصاد الرطب الصيفي", "harvest", ["farms_food", "family"], 210, 4, "published", 45, 5),
        (6, "Autumn vegetable harvest", "حصاد الخضار الخريفي", "harvest", ["farms_food", "family"], 300, 3, "pending", 40, 3),
        (9, "Camel dairy morning", "صباح ألبان الإبل", "farm_visit", ["farms_food", "heritage"], 150, 2, "pending", 55, 2),
        (2, "Emirati breakfast cooking class", "درس طبخ الفطور الإماراتي", "workshop", ["farms_food", "family"], 330, 2, "draft", 120, 0),
    ]
    future_events = [mk_event(bi, ten, tar, et, it, at(TODAY + timedelta(days=d), 9), hl, st, pr, sl)
                     for bi, ten, tar, et, it, d, hl, st, pr, sl in future_specs]

    # ---------------------------------------------------------------- bookings & check-ins
    def tier_for(count: int):
        eligible = [t for t in tiers if count >= t.min_stamps]
        return eligible[-1] if eligible else None

    ticket_n = 0

    def ticket() -> str:
        nonlocal ticket_n
        ticket_n += 1
        return f"TK-{ticket_n:04d}{''.join(R.choice(REF_ALPHABET) for _ in range(3))}"

    stamp_counts = dict(db.execute(select(Stamp.passport_holder_id, func.count()).group_by(Stamp.passport_holder_id)).all())
    for e in past_events:
        attendees = R.sample(holder_past_stamped, min(len(holder_past_stamped), R.randint(8, 14)))
        for h in attendees:
            t = tier_for(stamp_counts.get(h.id, 0))
            disc = t.discount_percent if t else Decimal(0)
            party = R.randint(1, 4)
            unit = money(e.base_price_aed * (100 - disc) / 100)
            roll = R.random()
            status = "checked_in" if roll < 0.75 else "no_show" if roll < 0.9 else "cancelled"
            checked = e.starts_at + timedelta(minutes=R.randint(-20, 30)) if status == "checked_in" else None
            db.add(Booking(event_id=e.id, passport_holder_id=h.id, party_size=party, tier_id_at_booking=t.id if t else None,
                           discount_percent_applied=disc, unit_price_aed=unit, total_aed=money(unit * party),
                           ticket_code=ticket(), status=status, checked_in_at=checked))
            if status == "checked_in" and e.gives_stamp:
                db.add(Stamp(passport_holder_id=h.id, business_id=e.host_business_id, source="event", event_id=e.id,
                             stamped_at=checked))
    for h in R.sample(holder_cur_stamped, min(len(holder_cur_stamped), 25)):
        t = tier_for(stamp_counts.get(h.id, 0))
        disc = t.discount_percent if t else Decimal(0)
        unit = money(festival_event.base_price_aed * (100 - disc) / 100)
        checked = R.random() < 0.8
        ts = festival_event.starts_at + timedelta(minutes=R.randint(-15, 20))
        db.add(Booking(event_id=festival_event.id, passport_holder_id=h.id, party_size=2,
                       tier_id_at_booking=t.id if t else None, discount_percent_applied=disc, unit_price_aed=unit,
                       total_aed=money(unit * 2), ticket_code=ticket(), status="checked_in" if checked else "no_show",
                       checked_in_at=ts if checked else None))
        if checked:
            db.add(Stamp(passport_holder_id=h.id, business_id=festival_event.host_business_id, source="event",
                         event_id=festival_event.id, stamped_at=ts))
    for e in future_events:
        if e.status != "published":
            continue
        for h in R.sample(holders, R.randint(3, 9)):
            t = tier_for(stamp_counts.get(h.id, 0))
            disc = t.discount_percent if t else Decimal(0)
            unit = money(e.base_price_aed * (100 - disc) / 100)
            party = R.randint(1, 3)
            db.add(Booking(event_id=e.id, passport_holder_id=h.id, party_size=party, tier_id_at_booking=t.id if t else None,
                           discount_percent_applied=disc, unit_price_aed=unit, total_aed=money(unit * party),
                           ticket_code=ticket(), status="booked"))
    db.flush()

    # ---------------------------------------------------------------- volunteering
    # The main demo student's hours are added separately below.
    active_students = [s for email, s in S.items()
                       if db.get(User, s.user_id).status == "active" and email != "student@rawi.test"]
    verifier = businesses[0].user_id
    for e in past_events:
        for s in R.sample(active_students, min(e.volunteer_slots, len(active_students))):
            roll = R.random()
            if roll < 0.8:
                db.add(VolunteerSignup(event_id=e.id, student_id=s.id, role_text="Guest welcome", status="attended",
                                       hours=Decimal(str(R.choice([3, 3.5, 4, 5, 6]))), verified_by=verifier,
                                       verified_at=e.ends_at + timedelta(hours=2)))
            else:
                db.add(VolunteerSignup(event_id=e.id, student_id=s.id, role_text="Guest welcome", status="no_show",
                                       verified_by=verifier, verified_at=e.ends_at + timedelta(hours=2)))
    upcoming = [e for e in future_events if e.status == "published"]
    for e, (semail, status) in zip(upcoming, [("minor@rawi.test", "approved"), ("stu03@rawi.test", "applied"),
                                              ("stu09@rawi.test", "applied"), ("stu10@rawi.test", "rejected"),
                                              ("stu04@rawi.test", "approved")]):
        db.add(VolunteerSignup(event_id=e.id, student_id=S[semail].id, role_text="Registration desk", status=status))
    # The main demo student gets enough verified hours for a certificate and the 10h badge.
    for e, h in zip(past_events[:3], (4, 4, 3)):
        db.add(VolunteerSignup(event_id=e.id, student_id=S["student@rawi.test"].id, role_text="Photographer",
                               status="attended", hours=Decimal(h), verified_by=verifier,
                               verified_at=e.ends_at + timedelta(hours=1)))
    db.flush()
    for s in S.values():
        total = db.scalar(select(func.coalesce(func.sum(VolunteerSignup.hours), 0)).where(
            VolunteerSignup.student_id == s.id, VolunteerSignup.status == "attended",
            VolunteerSignup.verified_at.is_not(None)))
        if total >= 10:
            db.add(Badge(student_id=s.id, kind="volunteer_10h", awarded_at=NOW - timedelta(days=30)))
        if total >= 25:
            db.add(Badge(student_id=s.id, kind="volunteer_25h", awarded_at=NOW - timedelta(days=10)))
    total_main = db.scalar(select(func.sum(VolunteerSignup.hours)).where(
        VolunteerSignup.student_id == S["student@rawi.test"].id, VolunteerSignup.status == "attended"))
    db.add(Certificate(student_id=S["student@rawi.test"].id, total_hours=total_main, issued_at=NOW - timedelta(days=14),
                       verification_code="RAWI-DEMO-CERT", pdf_path=None))

    # ---------------------------------------------------------------- orders & commissions
    code_by_biz = {cc.business_id: cc for cc in codes}
    repeat_phones = ["+971507770001", "+971507770002", "+971507770003", "+971507770004"]
    names = ["Ahmed", "Fatma", "Salem", "Mouza", "Obaid", "Alia", "John", "Priya", "Hassan", "Meera", "Reem", "Ali"]
    post_start = at(past.ends_on + timedelta(days=1), 9)
    order_n = 0
    for k in range(42):
        b = R.choice(businesses[:10])
        prods = [p for p in products[b.id] if p.is_available]
        lines = R.sample(prods, R.randint(1, min(3, len(prods))))
        items, total = [], Decimal(0)
        for p in lines:
            q = R.randint(1, 4)
            items.append({"product_id": str(p.id), "name": p.name_en, "name_ar": p.name_ar, "qty": q,
                          "unit_price": str(money(p.price_aed))})
            total += money(p.price_aed * q)
        cc = code_by_biz.get(b.id) if R.random() < 0.45 else None
        phone = R.choice(repeat_phones) if k % 3 == 0 else f"+9715088{R.randint(10000, 99999)}"
        during_festival = k % 4 == 0
        created = rand_between(*cur_window) if during_festival else rand_between(post_start, NOW - timedelta(hours=2))
        pool = holder_cur_stamped if during_festival else holder_past_stamped
        holder_id = R.choice(pool).id if (pool and R.random() < (0.7 if during_festival else 0.3)) else None
        roll = R.random()
        status = "fulfilled" if roll < 0.45 else "confirmed" if roll < 0.75 else "pending" if roll < 0.9 else "cancelled"
        order_n += 1
        o = Order(business_id=b.id, customer_name=R.choice(names), customer_phone=phone, passport_holder_id=holder_id,
                  items=items, total_aed=money(total), creator_code_id=cc.id if cc else None,
                  channel=R.choice(["whatsapp", "whatsapp", "pickup", "in_person"]), status=status,
                  reference=f"RW-{''.join(R.choice(REF_ALPHABET) for _ in range(3))}{order_n:02d}"[:9],
                  confirmed_at=created + timedelta(hours=R.randint(1, 30)) if status in ("confirmed", "fulfilled") else None)
        o.created_at = created
        db.add(o)
        db.flush()
        if cc and status in ("confirmed", "fulfilled"):
            amount = money(o.total_aed * cc.commission_percent / 100)
            paid = R.random() < 0.4
            db.add(Earning(student_id=cc.student_id, collaboration_id=cc.collaboration_id, order_id=o.id, type="commission",
                           amount_aed=amount, status="paid" if paid else "owed",
                           funding_source="business" if paid else None, paid_marked_by=b.user_id if paid else None,
                           paid_at=NOW - timedelta(days=R.randint(1, 20)) if paid else None))

    db.flush()
    print_logins()


def print_logins() -> None:
    print("\nSeed complete. Demo logins (password for all: demo1234)")
    print("  Organiser:            organiser@rawi.test")
    print("  Business (main demo): farm@rawi.test       (also biz02..biz12@rawi.test)")
    print("  Student (adult):      student@rawi.test")
    print("  Student (under 18):   minor@rawi.test")
    print("  Pending approvals:    pending-biz1@rawi.test, stu08@rawi.test (minor, consent pending),")
    print("                        stu14@rawi.test, stu15@rawi.test")
    print("  Certificate to verify: /verify/RAWI-DEMO-CERT\n")


if __name__ == "__main__":
    main()
