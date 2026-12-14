SUPPORTED_LOCALES = ("ru", "en")


_RU_TRANSLATIONS = {
    "Open menu": "Открыть меню",
    "Dashboard": "Личный кабинет",
    "Subscription": "Подписка",
    "Account": "Аккаунт",
    "Admin": "Админка",
    "Log out": "Выйти",
    "Log in": "Войти",
    "Sign up": "Регистрация",
    "Close": "Закрыть",
    "Create. Share. Grow.": "Создавай. Показывай. Развивайся.",
    "Welcome back": "С возвращением",
    "Log in to ResuMake": "Войти в ResuMake",
    "Continue building your professional profile.": "Продолжи работу над своим профессиональным профилем.",
    "Password": "Пароль",
    "No account yet?": "Нет аккаунта?",
    "Start with a clean slate": "Начни с чистого листа",
    "Create an account": "Создать аккаунт",
    "Build your resume and show your strengths.": "Собери резюме и покажи свои сильные стороны.",
    "Name": "Имя",
    "At least 8 characters.": "Не менее 8 символов.",
    "Confirm password": "Повтори пароль",
    "Create account": "Зарегистрироваться",
    "Already have an account?": "Уже есть аккаунт?",
}


def get_locale():
    from flask import current_app, session

    locale = session.get("locale", current_app.config.get("DEFAULT_LOCALE", "ru"))
    return locale if locale in SUPPORTED_LOCALES else "ru"


def translate(message, locale=None):
    locale = locale or get_locale()
    if locale == "ru":
        return _RU_TRANSLATIONS.get(message, message)
    return message
