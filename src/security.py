"""Application security helpers: authentication and Google Secret Manager."""

from __future__ import annotations

import hashlib
import hmac
import os


def require_demo_login() -> bool:
    """Optional development password gate; external IAP is preferred in production."""
    import streamlit as st

    configured = os.getenv("VEHICLE_DQ_PASSWORD", "").strip()
    if not configured:
        return True
    if st.session_state.get("authenticated", False):
        return True

    st.title("Secure access")
    password = st.text_input("Password", type="password")
    if st.button("Sign in"):
        supplied = hashlib.sha256(password.encode("utf-8")).digest()
        expected = hashlib.sha256(configured.encode("utf-8")).digest()
        if hmac.compare_digest(supplied, expected):
            st.session_state.authenticated = True
            st.rerun()
        else:
            st.error("Invalid password")
    st.stop()
    return False


def get_secret(secret_id: str, default: str = "") -> str:
    """Read a Secret Manager secret or fall back to an environment variable for local use."""
    env_name = secret_id.upper().replace("-", "_")
    environment_value = os.getenv(env_name)
    if environment_value:
        return environment_value

    project_id = os.getenv("GCP_PROJECT", os.getenv("GOOGLE_CLOUD_PROJECT", ""))
    if not project_id:
        return default
    try:
        from google.cloud import secretmanager

        client = secretmanager.SecretManagerServiceClient()
        name = f"projects/{project_id}/secrets/{secret_id}/versions/latest"
        response = client.access_secret_version(request={"name": name})
        return response.payload.data.decode("utf-8")
    except Exception:
        return default
