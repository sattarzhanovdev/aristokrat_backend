from datetime import timedelta
from pathlib import Path
import os

BASE_DIR = Path(__file__).resolve().parent.parent

# Секреты (ключи Finik и т.п.) — из файла .env рядом с manage.py, если он есть.
# Переменные, уже заданные в окружении, не перезаписываются.
try:
    from dotenv import load_dotenv

    load_dotenv(BASE_DIR / ".env")
except ImportError:
    pass


SECRET_KEY = os.getenv("DJANGO_SECRET_KEY") or "dev-secret"
DEBUG = True
ALLOWED_HOSTS = ["*"]

INSTALLED_APPS = [
    "jazzmin",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # 3rd party
    "rest_framework",
    "corsheaders",
    # local
    "api",
    "billing",
]

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

# Разреши фронту доступ
CORS_ALLOW_CREDENTIALS = True
CORS_ALLOWED_ORIGINS = [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "https://aristokrat-app.netlify.app",
    "https://dev--aristokrat-app.netlify.app",  # тестовая сборка ветки dev
]
CSRF_TRUSTED_ORIGINS = [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "https://aristokrat-app.netlify.app",
    "https://dev--aristokrat-app.netlify.app",  # тестовая сборка ветки dev
]

# По желанию, но полезно:
CORS_ALLOW_HEADERS = list(sorted(set([
    "authorization", "content-type", "accept", "origin",
    "x-csrftoken", "x-requested-with",
])))
CORS_EXPOSE_HEADERS = ["Content-Type", "Authorization"]

# === Cookies для кросс-домена ===
# Для production (https) » True / "None". На localhost по http "None" не работает;
# поэтому: в DEV можно СДЕЛАТЬ fallback: если DEBUG=True, то Lax+False.
if DEBUG:
    SESSION_COOKIE_SECURE = False
    CSRF_COOKIE_SECURE = False
    SESSION_COOKIE_SAMESITE = "Lax"
    CSRF_COOKIE_SAMESITE = "Lax"
else:
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SESSION_COOKIE_SAMESITE = "None"
    CSRF_COOKIE_SAMESITE = "None"

ROOT_URLCONF = "aristokrat_backend.urls"
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [],
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.debug",
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
    ]},
}]
WSGI_APPLICATION = "aristokrat_backend.wsgi.application"

DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": os.getenv("DJANGO_DB_PATH") or BASE_DIR / "db.sqlite3"}}

AUTH_PASSWORD_VALIDATORS = []
LANGUAGE_CODE = "ru-ru"
TIME_ZONE = "Asia/Bishkek"  # сроки оплаты и блокировка считаются по местному времени ЖК
USE_I18N = True
USE_TZ = True
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"   # папка, куда collectstatic всё сложит

REST_FRAMEWORK = {
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.AllowAny",
    ],
}

# ============= JAZZMIN CONFIG =============
JAZZMIN_SETTINGS = {
    "site_title": "Аристократ",
    "site_header": "Аристократ - Администрация",
    "site_brand": "Аристократ",
    "site_logo": None,
    "welcome_sign": "Добро пожаловать в панель администратора",
    "copyright": "Аристократ © 2024-2025",
    
    # Цветовая схема
    "topmenu_links": [],
    
    "show_sidebar": True,
    "navigation_expanded": True,
    
    # Боковое меню
    "order_with_respect_to": [
        "api",
        "api.SimpleUser",
        "api.ResidentProfile",
        "api.House",
        "api.Entrance",
        "api.Apartment",
        "api.Device",
    ],
    
    # Кастомизация
    "icons": {
        "auth": "fas fa-user-shield",
        "auth.user": "fas fa-user",
        "auth.Group": "fas fa-users",
        
        "api.SimpleUser": "fas fa-users",
        "api.ResidentProfile": "fas fa-home",
        "api.House": "fas fa-building",
        "api.Entrance": "fas fa-door-open",
        "api.Apartment": "fas fa-door-closed",
        "api.Device": "fas fa-microchip",
    },
    
    "default_icon_parents": "fas fa-chevron-right",
    "default_icon_children": "fas fa-arrow-right",
    
    # Темы
    "theme": "darkly",
    
    # Колонки в листе
    "list_per_page": 25,
    
    # Язык
    "language_code": "ru",
}

JAZZMIN_UI_TWEAKS = {
    "navbar_small": False,
    "footer_small": False,
    "body_small": False,
    "sign_in_page_template": None,
    "welcome_sign": "Добро пожаловать",
    "login_logo": None,
    "login_logo_path": None,
    "admin_header_small": False,
    "sidebar_nav_small_text": False,
    "sidebar_disable_auto_expand": False,
    "related_modal_theme": "dark",
}


# ---------- Счета и оплаты ----------
# Валюта счетов (ISO-код) и как её показывать людям.
BILLING_CURRENCY = (os.getenv("BILLING_CURRENCY") or "KGS")
BILLING_CURRENCY_LABEL = (os.getenv("BILLING_CURRENCY_LABEL") or "сом")
# Онлайн-оплата: "" — выключена (только отметка админом), "demo" — тестовая страница
# оплаты БЕЗ списания денег (житель сможет «оплатить» сам — только для проверки!).
# Сюда же подставляется код реального провайдера, когда он будет подключён.
BILLING_PROVIDER = os.getenv("BILLING_PROVIDER", "")
# Куда вернуть жителя после оплаты, если приложение не передало свой адрес.
BILLING_RETURN_URL = (os.getenv("BILLING_RETURN_URL") or "https://aristokrat-app.netlify.app/bills")
BILLING_EXTRA_RETURN_ORIGINS = ["capacitor://localhost", "http://localhost"]
BILLING_SUPPORT_PHONE = os.getenv("BILLING_SUPPORT_PHONE", "")
# Служебные аккаунты (мусоровоз и т.п.): номер «квартиры» 10000. Массовые счета
# («всем», «всем с паркингом») им не выставляются; выбрать вручную можно.
BILLING_SERVICE_APARTMENTS = ["10000"]
# Если житель нажал «Оплатить» повторно, пока прошлая попытка ещё открыта,
# отдаём ту же ссылку, чтобы не было двух списаний за один счёт.
BILLING_PENDING_REUSE_MINUTES = 15
# Публичный адрес этого сервера — из него строится адрес уведомлений для платёжной системы.
BILLING_PUBLIC_URL = (os.getenv("BILLING_PUBLIC_URL") or "https://aristokratamanat.pythonanywhere.com")

# ---------- Finik (BILLING_PROVIDER=finik) ----------
# Все ключи — только в переменных окружения сервера, никогда в коде и не во фронтенде.
# Без любого из трёх ключей онлайн-оплата считается выключенной.
FINIK_API_KEY = os.getenv("FINIK_API_KEY", "")         # x-api-key из кабинета Finik
FINIK_ACCOUNT_ID = os.getenv("FINIK_ACCOUNT_ID", "")   # счёт Finik, куда приходят деньги
# Свой приватный RSA-ключ (PEM). В одну строку можно записать с \n вместо переводов строк.
FINIK_PRIVATE_KEY = os.getenv("FINIK_PRIVATE_KEY", "").replace("\\n", "\n")
FINIK_BETA = os.getenv("FINIK_BETA", "0") == "1"       # 1 — тестовый контур Finik, деньги не списываются
FINIK_NAME = (os.getenv("FINIK_NAME") or "Aristokrat")     # название на странице оплаты
FINIK_QR_TTL_MINUTES = int(os.getenv("FINIK_QR_TTL_MINUTES") or 60)  # сколько живёт QR
FINIK_TIMEOUT_SECONDS = int(os.getenv("FINIK_TIMEOUT_SECONDS") or 15)
# Посредник в КР (relay/finik_relay.py), если Finik не пускает IP хостинга. Пусто — запросы напрямую.
FINIK_RELAY_URL = os.getenv("FINIK_RELAY_URL", "")      # например https://finik-relay.example.kg
FINIK_RELAY_TOKEN = os.getenv("FINIK_RELAY_TOKEN", "")  # тот же пароль, что RELAY_TOKEN у посредника
# 1 — запрос в Finik отправляет мобильное приложение жителя (с его IP в КР), сервер только подписывает.
# Нужно, пока Finik не пускает IP хостинга. В веб-версии оплата тогда недоступна.
FINIK_CLIENT_SEND = os.getenv("FINIK_CLIENT_SEND", "0") == "1"
