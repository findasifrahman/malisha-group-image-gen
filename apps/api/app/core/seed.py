from uuid import UUID

from sqlalchemy import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.models import Brand, User


DEV_USER_ID = UUID("00000000-0000-0000-0000-000000000001")


CORE_BRANDS = [
    {
        "slug": "malishaedu",
        "name": "MalishaEdu",
        "description": "Education-focused brand content and campaigns.",
        "primary_color": "#2F80ED",
        "secondary_color": "#56CCF2",
        "logo_placeholder": "malishaedu-logo",
        "contact_info": {
            "email": "hello@malishaedu.com",
            "phone": "+880-0000-000000",
            "website": "https://malishaedu.com/",
            "address": "Bangladesh",
        },
        "voice_tone": "clear, supportive, instructive",
        "default_language": "en",
    },
    {
        "slug": "brhc",
        "name": "BRHC",
        "description": "Healthcare brand content for modern hospital and clinic communications.",
        "primary_color": "#1F6E8C",
        "secondary_color": "#99C2D4",
        "logo_placeholder": "brhc-logo",
        "contact_info": {
            "email": "info@chinahealthcare.center",
            "phone": "+86-0000-000000",
            "website": "https://www.chinahealthcare.center/",
            "address": "China",
        },
        "voice_tone": "professional, caring, credible",
        "default_language": "en",
    },
    {
        "slug": "easylink",
        "name": "EasyLink",
        "description": "Conversion and lead-gen focused campaigns.",
        "primary_color": "#00A86B",
        "secondary_color": "#8DE1B7",
        "logo_placeholder": "easylink-logo",
        "contact_info": {
            "email": "hello@gzeasylink.com",
            "phone": "+880-0000-000001",
            "website": "https://www.gzeasylink.com/",
            "address": "Guangzhou",
        },
        "voice_tone": "direct, practical, persuasive",
        "default_language": "en",
    },
    {
        "slug": "al-barakah",
        "name": "Al-Barakah Restaurant",
        "description": "Faith-aligned restaurant marketing and community content.",
        "primary_color": "#7C5C3D",
        "secondary_color": "#D8C3A5",
        "logo_placeholder": "al-barakah-logo",
        "contact_info": {
            "email": "hello@albarakah.com",
            "phone": "+880-0000-000002",
            "website": "https://www.facebook.com/albarakahrestaurantguangzhou",
            "address": "Guangzhou",
        },
        "voice_tone": "warm, respectful, trust-building",
        "default_language": "en",
    },
    {
        "slug": "healthcare",
        "name": "Healthcare",
        "description": "Health and wellness communications.",
        "primary_color": "#C81E3A",
        "secondary_color": "#FFB4C4",
        "logo_placeholder": "healthcare-logo",
        "contact_info": {
            "email": "hello@healthcare.com",
            "phone": "+880-0000-000003",
            "website": "",
            "address": "",
        },
        "voice_tone": "credible, calm, reassuring",
        "default_language": "en",
    },
    {
        "slug": "chimpex-international",
        "name": "Chimpex International",
        "description": "Import/export and international business campaign content.",
        "primary_color": "#4C1D95",
        "secondary_color": "#A78BFA",
        "logo_placeholder": "chimpex-logo",
        "contact_info": {
            "email": "hello@chimpex.com",
            "phone": "+880-0000-000004",
            "website": "https://ychimpex.vercel.app/",
            "address": "",
        },
        "voice_tone": "global, polished, strategic",
        "default_language": "en",
    },
]


async def ensure_core_brands(session: AsyncSession) -> None:
    existing_user = await session.get(User, DEV_USER_ID)
    if existing_user is None:
        session.add(
            User(
                id=DEV_USER_ID,
                email="dev@malisha-group.local",
                name="Malisha Dev",
                timezone="Asia/Dhaka",
                locale="en",
            )
        )

    for brand in CORE_BRANDS:
        existing = await session.exec(select(Brand).where(Brand.slug == brand["slug"]))
        if existing.first():
            continue
        session.add(
            Brand(
                slug=brand["slug"],
                name=brand["name"],
                description=brand["description"],
                primary_color=brand["primary_color"],
                secondary_color=brand["secondary_color"],
                logo_placeholder=brand["logo_placeholder"],
                contact_info=brand["contact_info"],
                voice_tone=brand["voice_tone"],
                default_language=brand["default_language"],
            )
        )
    await session.commit()
