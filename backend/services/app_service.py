import streamlit as st
from backend.services import rules_service, accounts_service
import config

@st.cache_data(show_spinner=False)
def _load_global_context_cached(cache_scope=""):
    # 1. Load Categories via Rules Service
    category_data = rules_service.get_all_categories()
    category_options = list(category_data.keys())

    # 2. Load Accounts via Accounts Service
    account_map = accounts_service.load_account_map()

    # 3. Get Configs
    table_id = config.get_table_id()

    return category_data, category_options, account_map, table_id


def load_global_context():
    """
    Loads all static data needed to start the app.
    Cached per user/session scope so data never leaks across concurrent users.
    """
    return _load_global_context_cached(cache_scope=config.get_cache_scope())