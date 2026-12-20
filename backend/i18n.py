"""
Lightweight French / English internationalization (i18n) layer for Finoob.

Defaults to English (`"en"`) in personal mode; in family mode reads the
household's chosen language (`"fr"` or `"en"`) from `settings.dim_config`
(cached in session_state for fast zero-query rendering).
"""

import threading

import streamlit as st

SUPPORTED_LANGUAGES = ("en", "fr")
_LANG_LOCAL = threading.local()

TRANSLATIONS: dict[str, dict[str, str]] = {
    # Navigation & Sections
    "nav.dashboard": {"en": "Dashboard", "fr": "Tableau de bord"},
    "nav.section.balance_sheet": {"en": "⚖️ Balance Sheet", "fr": "⚖️ Patrimoine"},
    "nav.accounts": {"en": "Cash & Accounts", "fr": "Comptes & Trésorerie"},
    "nav.assets": {"en": "Assets & Investments", "fr": "Actifs & Placements"},
    "nav.liabilities": {"en": "Liabilities", "fr": "Crédits & Dettes"},
    "nav.section.transactions": {"en": "🔄 Transactions", "fr": "🔄 Opérations"},
    "nav.import": {"en": "Import & Sync", "fr": "Synchronisation & Import"},
    "nav.rules": {"en": "Categories & Rules", "fr": "Catégories & Règles"},
    "nav.section.tools": {"en": "🛠️ Tools", "fr": "🛠️ Outils"},
    "nav.sql": {"en": "SQL Explorer", "fr": "Explorateur SQL"},
    "nav.settings": {"en": "Settings & Backup", "fr": "Paramètres & Sauvegarde"},

    # Sidebar & Auth
    "sidebar.signed_in_as": {"en": "Signed in as", "fr": "Connecté en tant que"},
    "sidebar.language": {"en": "Language", "fr": "Langue"},
    "sidebar.drive_synced": {"en": "Synced to Google Drive", "fr": "Synchronisé sur Google Drive"},
    "sidebar.drive_syncing": {"en": "Syncing to Google Drive...", "fr": "Synchronisation Google Drive..."},
    "sidebar.drive_error": {"en": "Drive sync error", "fr": "Erreur de synchronisation Drive"},
    "sidebar.drive_sync_now": {"en": "☁️ Sync to Drive Now", "fr": "☁️ Synchroniser sur Drive"},
    "sidebar.sign_out": {"en": "🚪 Sign Out", "fr": "🚪 Se déconnecter"},

    # Login & Welcome
    "auth.title": {"en": "Welcome to Finoob", "fr": "Bienvenue sur Finoob"},
    "auth.subtitle": {
        "en": "Private personal finance hub — your data stays in your own Google Drive.",
        "fr": "Suivi de finances personnelles privé — vos données restent dans votre propre Google Drive.",
    },
    "auth.privacy_note": {
        "en": "🔒 Your database (`Finoob/finoob.duckdb`) is stored exclusively in your personal Google Drive and is never saved to our server disk.",
        "fr": "🔒 Votre base de données (`Finoob/finoob.duckdb`) est stockée exclusivement dans votre Google Drive personnel et n'est jamais enregistrée sur notre serveur.",
    },
    "auth.sign_in_btn": {"en": "Sign in with Google", "fr": "Se connecter avec Google"},
    "auth.not_allowed": {
        "en": "This Google account is not on the family allowlist. Please ask the administrator to add your email.",
        "fr": "Ce compte Google n'est pas autorisé. Veuillez demander à l'administrateur d'ajouter votre adresse e-mail.",
    },
    "auth.first_time_title": {"en": "Choose your language to get started", "fr": "Choisissez votre langue pour commencer"},
    "auth.first_time_desc": {
        "en": "We'll create your private `Finoob/finoob.duckdb` file in your Google Drive with starter categories in your chosen language.",
        "fr": "Nous allons créer votre fichier privé `Finoob/finoob.duckdb` dans votre Google Drive avec des catégories de départ dans la langue choisie.",
    },
    "auth.create_db_btn": {"en": "🚀 Create My Private Space", "fr": "🚀 Créer mon espace privé"},
    "auth.conflict_warning": {
        "en": "Your Google Drive file was updated from another tab or device.",
        "fr": "Votre fichier Google Drive a été modifié depuis un autre onglet ou appareil.",
    },
    "auth.reload_from_drive": {"en": "⬇️ Reload Latest from Drive", "fr": "⬇️ Recharger depuis Drive"},
    "auth.overwrite_drive": {"en": "⬆️ Keep My Changes & Overwrite", "fr": "⬆️ Garder mes modifications"},

    # Onboarding (Empty Dashboard)
    "onboarding.title": {"en": "👋 Welcome! Let's set up your finances in 3 easy steps", "fr": "👋 Bienvenue ! Configurez vos finances en 3 étapes simples"},
    "onboarding.step1": {
        "en": "**1. Connect your bank** — Go to *Import & Sync* and select your bank to connect securely via Open Banking (or upload a CSV statement).",
        "fr": "**1. Connectez votre banque** — Allez dans *Synchronisation & Import* et choisissez votre banque pour la connecter en toute sécurité (ou importez un relevé CSV).",
    },
    "onboarding.step2": {
        "en": "**2. Sync & categorize** — Pull your recent transactions in one click and review suggested categories.",
        "fr": "**2. Synchronisez & catégorisez** — Récupérez vos opérations en un clic et validez les catégories proposées.",
    },
    "onboarding.step3": {
        "en": "**3. Track your dashboard** — Your cash flow, spending breakdown, and savings rate update automatically.",
        "fr": "**3. Suivez votre tableau de bord** — Vos revenus, dépenses et épargne se mettent à jour automatiquement.",
    },
    "onboarding.cta_import": {"en": "📥 Go to Import & Sync", "fr": "📥 Aller à Synchronisation & Import"},
    "onboarding.cta_settings": {"en": "⚙️ Customize Modules & Language", "fr": "⚙️ Personnaliser les modules & la langue"},

    # Page Titles
    "page.dashboard.title": {"en": "📊 Financial Dashboard & Insights", "fr": "📊 Tableau de bord financier"},
    "page.accounts.title": {"en": "💳 Cash & Accounts", "fr": "💳 Comptes & Trésorerie"},
    "page.assets.title": {"en": "📈 Assets & Investments", "fr": "📈 Actifs & Placements"},
    "page.liabilities.title": {"en": "📉 Liabilities & Mortgage", "fr": "📉 Crédits & Prêt immobilier"},
    "page.import.title": {"en": "📥 Import & Sync", "fr": "📥 Synchronisation & Import"},
    "page.rules.title": {"en": "🏷️ Categories & Rules", "fr": "🏷️ Catégories & Règles"},
    "page.settings.title": {"en": "⚙️ Settings & Backup", "fr": "⚙️ Paramètres & Sauvegarde"},

    # Settings Page
    "settings.lang_section": {"en": "🌐 Language", "fr": "🌐 Langue"},
    "settings.lang_help": {"en": "Choose the interface language for your household.", "fr": "Choisissez la langue de l'interface pour votre foyer."},
    "settings.modules_section": {"en": "🧩 Enabled Modules", "fr": "🧩 Modules activés"},
    "settings.modules_help": {
        "en": "Dashboard, Cash & Accounts, Import & Sync, and Categories are always enabled. Turn on extra modules below if you need them.",
        "fr": "Tableau de bord, Comptes, Synchronisation et Catégories sont toujours activés. Activez les modules supplémentaires ci-dessous selon vos besoins.",
    },
    "settings.mod_property": {"en": "🏡 Property / Real Estate", "fr": "🏡 Immobilier"},
    "settings.mod_mortgage": {"en": "📉 Mortgage & Simulator", "fr": "📉 Prêt immobilier & Simulateur"},
    "settings.mod_loans": {"en": "🤝 Loans Given (Receivables)", "fr": "🤝 Prêts accordés"},
    "settings.mod_pension": {"en": "🏦 Pension / Retirement", "fr": "🏦 Retraite / PER"},
    "settings.mod_stocks": {"en": "📊 Stocks & Equity", "fr": "📊 Actions & Bourse"},
    "settings.save_btn": {"en": "💾 Save Settings", "fr": "💾 Enregistrer les paramètres"},
    "settings.saved_ok": {"en": "✅ Settings saved!", "fr": "✅ Paramètres enregistrés !"},
    "settings.backup_section": {"en": "☁️ Your Data & Backup", "fr": "☁️ Vos données & Sauvegarde"},
    "settings.backup_desc": {
        "en": "Your financial database is stored in your own Google Drive at **`Finoob/finoob.duckdb`** and saved automatically after every change.",
        "fr": "Votre base financière est enregistrée dans votre propre Google Drive dans **`Finoob/finoob.duckdb`** et sauvegardée automatiquement après chaque modification.",
    },
    "settings.download_btn": {"en": "⬇️ Download Backup (.duckdb)", "fr": "⬇️ Télécharger une sauvegarde (.duckdb)"},

    # Open Banking Dynamic Picker & Account Mapping
    "ob.connect_header": {"en": "🔗 Connect a Bank (Open Banking)", "fr": "🔗 Connecter une banque (Open Banking)"},
    "ob.country_label": {"en": "Country", "fr": "Pays"},
    "ob.bank_label": {"en": "Select Your Bank", "fr": "Choisissez votre banque"},
    "ob.connect_btn": {"en": "🔐 Connect Bank", "fr": "🔐 Connecter cette banque"},
    "ob.sync_all_btn": {"en": "🔄 Sync All Connected Banks", "fr": "🔄 Synchroniser toutes mes banques"},
    "ob.csv_fallback": {"en": "📄 Upload Bank Statement (CSV / Excel)", "fr": "📄 Importer un relevé bancaire (CSV / Excel)"},
    "ob.session_activated": {
        "en": "✅ Bank Connected ({count} account(s) found)",
        "fr": "✅ Banque connectée ({count} compte(s) trouvé(s))",
    },
    "ob.map_caption": {
        "en": "Choose how each bank account should appear in Finoob (either link to an existing account or create a new one).",
        "fr": "Choisissez comment chaque compte bancaire doit apparaître dans Finoob (lier à un compte existant ou en créer un nouveau).",
    },
    "ob.map_target_label": {"en": "Link to Finoob account:", "fr": "Associer au compte Finoob :"},
    "ob.create_new_opt": {"en": "➕ Create New Account in Finoob", "fr": "➕ Créer un nouveau compte dans Finoob"},
    "ob.display_name_label": {
        "en": "Account Display Name (shown in Finoob)",
        "fr": "Nom affiché dans Finoob",
    },
    "ob.display_name_help": {
        "en": "Friendly label you'll see in your dashboard and account list (e.g. 'bank_b Checking' or 'bank_c Savings').",
        "fr": "Nom lisible affiché dans votre tableau de bord et la liste des comptes (ex. « bank_b Compte courant » ou « Livret A »).",
    },
    "ob.owner_label": {"en": "Account Owner (Household split)", "fr": "Titulaire (Répartition du foyer)"},
    "ob.owner_help": {
        "en": "Optional: identifies who owns this account so couples can compare individual vs. joint spending. Leave as Joint/Commun if tracking everything together; you can add names anytime in Cash & Accounts.",
        "fr": "Optionnel : indique à qui appartient ce compte pour comparer les dépenses par personne dans un foyer. Laissez « Commun » si vous suivez tout ensemble (vous pouvez ajouter des prénoms dans Comptes & Trésorerie).",
    },
    "ob.btn_create_link": {"en": "➕ Create & Link", "fr": "➕ Créer & Lier"},
    "ob.btn_save_map": {"en": "🔗 Save Mapping", "fr": "🔗 Enregistrer"},
    "ob.btn_dismiss": {"en": "✖️ Dismiss", "fr": "✖️ Fermer"},
    "ob.acct_checking": {"en": "Checking", "fr": "Compte courant"},
    "ob.acct_savings": {"en": "Savings", "fr": "Épargne"},
    "ob.acct_card": {"en": "Card", "fr": "Carte"},
    "ob.acct_default": {"en": "Account", "fr": "Compte"},
}

# Starter categories seeded when initializing a brand-new empty DB
STARTER_CATEGORIES_EN: list[tuple[str, str]] = [
    ("Salary & Income", "Income"),
    ("Groceries", "Essentials"),
    ("Housing & Rent", "Essentials"),
    ("Utilities & Bills", "Essentials"),
    ("Transport", "Essentials"),
    ("Health & Medical", "Essentials"),
    ("Insurance", "Essentials"),
    ("Dining & Restaurants", "Discretionary"),
    ("Shopping", "Discretionary"),
    ("Travel & Holidays", "Discretionary"),
    ("Entertainment & Subscriptions", "Discretionary"),
    ("Savings & Investments", "Savings"),
    ("Mortgage", "Essentials"),
    ("Transfer from/to self", "Transfer"),
    ("Reimbursement", "Transfer"),
    ("Other", "Discretionary"),
]

STARTER_CATEGORIES_FR: list[tuple[str, str]] = [
    ("Salaire & Revenus", "Income"),
    ("Courses & Alimentation", "Essentials"),
    ("Logement & Loyer", "Essentials"),
    ("Factures & Énergie", "Essentials"),
    ("Transports", "Essentials"),
    ("Santé & Mutuelle", "Essentials"),
    ("Assurances", "Essentials"),
    ("Restaurants & Sorties", "Discretionary"),
    ("Achats & Shopping", "Discretionary"),
    ("Voyages & Vacances", "Discretionary"),
    ("Loisirs & Abonnements", "Discretionary"),
    ("Épargne & Placements", "Savings"),
    ("Prêt immobilier", "Essentials"),
    ("Virement interne", "Transfer"),
    ("Remboursement", "Transfer"),
    ("Autre", "Discretionary"),
]


def get_language() -> str:
    """Returns active UI language ('en' or 'fr')."""
    try:
        lang = st.session_state.get("finoob_language")
        if lang in SUPPORTED_LANGUAGES:
            return lang
    except Exception:
        pass
    lang = getattr(_LANG_LOCAL, "lang", None)
    return lang if lang in SUPPORTED_LANGUAGES else "en"


def set_language(lang: str) -> str:
    """Sets active UI language in session_state (and thread-local fallback)."""
    clean = str(lang or "en").strip().lower()
    if clean not in SUPPORTED_LANGUAGES:
        clean = "en"
    _LANG_LOCAL.lang = clean
    try:
        st.session_state["finoob_language"] = clean
    except Exception:
        pass
    return clean


def t(key: str, lang: str | None = None, **kwargs) -> str:
    """Translates a key for the active (or given) language, falling back to English."""
    active_lang = lang if lang in SUPPORTED_LANGUAGES else get_language()
    entry = TRANSLATIONS.get(key)
    if not entry:
        return key
    text = entry.get(active_lang) or entry.get("en") or key
    if kwargs:
        try:
            return text.format(**kwargs)
        except Exception:
            return text
    return text
