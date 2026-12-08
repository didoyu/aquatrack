"""AquaTrack Django settings."""
import os
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def env_list(name, default=""):
    return [x.strip() for x in os.getenv(name, default).split(",") if x.strip()]


SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "dev-only-insecure-key-change-me")
DEBUG = os.getenv("DJANGO_DEBUG", "True") == "True"
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,aquatrack.local")

EMAIL_BACKEND = os.getenv(
    "EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend")
EMAIL_HOST = os.getenv("EMAIL_HOST", "")
EMAIL_PORT = int(os.getenv("EMAIL_PORT", "587"))
EMAIL_USE_TLS = os.getenv("EMAIL_USE_TLS", "True").lower() == "true"
EMAIL_USE_SSL = os.getenv("EMAIL_USE_SSL", "False").lower() == "true"
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
EMAIL_TIMEOUT = int(os.getenv("EMAIL_TIMEOUT", "5"))
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", "AquaTrack <noreply@aquatrack.local>")

INSTALLED_APPS = [
    "config.admin.SuperuserAdminConfig",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # third party
    "rest_framework",
    "corsheaders",
    "django_filters",
    "drf_spectacular",
    # AquaTrack apps
    "accounts",
    "monitoring",
    "detection",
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

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

if os.getenv("DB_ENGINE", "postgres") == "postgres":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.getenv("DB_NAME", "aquatrack"),
            "USER": os.getenv("DB_USER", "postgres"),
            "PASSWORD": os.getenv("DB_PASSWORD", ""),
            "HOST": os.getenv("DB_HOST", "localhost"),
            "PORT": os.getenv("DB_PORT", "5432"),
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }

AUTH_USER_MODEL = "accounts.User"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "Asia/Manila"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ---------------------------------------------------------------- DRF / JWT
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_FILTER_BACKENDS": [
        "django_filters.rest_framework.DjangoFilterBackend",
        "rest_framework.filters.OrderingFilter",
    ],
    "DEFAULT_PAGINATION_CLASS": "monitoring.pagination.StandardPagination",
    "PAGE_SIZE": 50,
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
}

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(hours=2),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=7),
}

SPECTACULAR_SETTINGS = {
    "TITLE": "AquaTrack API",
    "DESCRIPTION": "Smart water usage monitoring, leak anomaly detection and billing forecasting.",
    "VERSION": "1.0.0",
}

# ---------------------------------------------------------------- CORS
CORS_ALLOWED_ORIGINS = env_list(
    "CORS_ALLOWED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
)

# ---------------------------------------------------------------- AquaTrack rules
AQUATRACK = {
    # Experimental ML deployment switch. When disabled, use edge/rule fallback only.
    "EXPERIMENTAL_ML_ENABLED": os.getenv("AQUATRACK_ML_ENABLED", "True").lower() == "true",
    "ML_DEPLOYED_MODEL": os.getenv("AQUATRACK_ML_MODEL", "One-Class SVM"),
    "ML_WINDOW_MINUTES": int(os.getenv("AQUATRACK_ML_WINDOW_MINUTES", "60")),
    "ML_STRIDE_MINUTES": int(os.getenv("AQUATRACK_ML_STRIDE_MINUTES", "15")),
    "ML_EXPECTED_SAMPLING_INTERVAL_SECONDS": int(os.getenv(
        "AQUATRACK_ML_SAMPLING_SECONDS", "60")),
    # Explicitly disabled: normal ML classifications do not become rule anomalies.
    "HYBRID_RULE_FALLBACK_ENABLED": os.getenv(
        "AQUATRACK_HYBRID_RULE_FALLBACK", "False").lower() == "true",
    # Business rule 4: two-stage leak alert thresholds (hours of continuous abnormal usage)
    "STAGE1_HOURS": 24,
    "STAGE2_HOURS": 48,
    # A gap of normal readings shorter than this does not end an anomaly event
    "ANOMALY_GRACE_MINUTES": 30,
    # Rule-based fallback detector: flow that never returns to ~zero for this long is abnormal.
    # (Legit events such as tank filling / irrigation usually end within 2-6 h.)
    "ZERO_FLOW_THRESHOLD": 0.05,       # L/min at or below this counts as "no flow"
    "CONTINUOUS_FLOW_MINUTES": 360,    # 6 hours
    # Business rule 5: leak category heuristics (passive leak vs active breach)
    "ACTIVE_BREACH_FLOW": 6.0,         # L/min
    "ACTIVE_BREACH_PRESSURE_DROP": 0.15,  # 15% below baseline
    # Sensor reports every 5 seconds; tolerate up to a minute without contact.
    "DEVICE_OFFLINE_MINUTES": 1,
    # Ingest safety
    "MAX_BATCH_SIZE": 1000,
    "MAX_FUTURE_MINUTES": 10,
}
