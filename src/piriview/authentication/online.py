"""Supabase account boundary. No imaging or project payload enters this module."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import tempfile
from uuid import UUID

import httpx

from piriview.core.provenance import UserIdentity, account_identity

INVALID_CREDENTIALS = "Incorrect username/email or password."

class AccountUnavailable(ValueError):
    pass

class ProfileRequired(ValueError):
    pass


def normalize_username(value: str) -> str:
    name = str(value or "").strip()
    if not name or len(name) > 64 or "@" in name or any(ord(c) < 32 or ord(c) == 127 for c in name):
        raise ValueError("Enter a username of 1–64 characters without @ or control characters.")
    return name.lower()


@dataclass(frozen=True)
class OnlineProfile:
    user_id: str
    username: str
    display_name: str
    email: str

    def __post_init__(self):
        if not isinstance(self.user_id, str) or str(UUID(self.user_id)) != self.user_id:
            raise ValueError('Invalid online account identity')
        if not all(isinstance(value, str) and value.strip() for value in
                   (self.username, self.display_name, self.email)):
            raise ValueError('Incomplete online account profile')

    @property
    def identity(self) -> UserIdentity:
        return UserIdentity(self.user_id, self.username)


class SessionState:
    """Non-secret last verified identity; never holds passwords or tokens."""

    def __init__(self, path: Path):
        self.path = Path(path)

    @staticmethod
    def _seal(profile: OnlineProfile, key: str) -> str:
        payload = json.dumps(vars(profile), ensure_ascii=False, sort_keys=True).encode("utf-8")
        return hmac.new(bytes.fromhex(key), payload, hashlib.sha256).hexdigest()

    def load(self, key: str | None) -> OnlineProfile | None:
        if not key:
            return None
        if not self.path.exists():
            return None
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if set(data) != {"schema_version", "verified_profile", "proof"} or data["schema_version"] != 1:
                return None
            profile = data["verified_profile"]
            if set(profile) != {"user_id", "username", "display_name", "email"}:
                return None
            result = OnlineProfile(**profile)
            return result if hmac.compare_digest(data["proof"], self._seal(result, key)) else None
        except (OSError, ValueError, TypeError, KeyError):
            return None

    def save_verified(self, profile: OnlineProfile, key: str) -> None:
        data = {"schema_version": 1, "verified_profile": vars(profile),
                "proof": self._seal(profile, key)}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.path.parent,
                                         prefix="online-", suffix=".tmp", delete=False) as file:
            temporary = Path(file.name)
            json.dump(data, file, ensure_ascii=False)
            file.flush()
            os.fsync(file.fileno())
        try:
            os.chmod(temporary, 0o600)
            os.replace(temporary, self.path)
            os.chmod(self.path, 0o600)
        finally:
            temporary.unlink(missing_ok=True)


class KnownProfiles:
    """Verified public profiles on this installation; no session credentials."""

    def __init__(self, path: Path):
        self.path = Path(path)

    def load(self, key: str | None) -> tuple[OnlineProfile, ...]:
        if not key or not self.path.exists():
            return ()
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            if set(data) != {'schema_version', 'profiles', 'proof'} or data['schema_version'] != 1:
                raise ValueError('Invalid known account directory')
            profiles = data['profiles']
            if not isinstance(profiles, list) or len(profiles) > 1000:
                raise ValueError('Invalid known account directory')
            raw = json.dumps(profiles, ensure_ascii=False, sort_keys=True).encode('utf-8')
            digest = hmac.new(bytes.fromhex(key), raw, hashlib.sha256).hexdigest()
            if not hmac.compare_digest(data['proof'], digest):
                raise ValueError('Known account directory has changed')
            result = tuple(OnlineProfile(**p) for p in profiles if isinstance(p, dict)
                           and set(p) == {'user_id', 'username', 'display_name', 'email'})
            if len(result) != len(profiles) or len({p.user_id for p in result}) != len(result):
                raise ValueError('Invalid known account directory')
            return result
        except (OSError, TypeError, KeyError, ValueError) as error:
            raise ValueError('Verified account directory is unavailable; sign in again.') from error

    def save_verified(self, profile: OnlineProfile, key: str) -> None:
        profiles = {p.user_id: p for p in self.load(key)}
        profiles[profile.user_id] = profile
        if len(profiles) > 1000:
            raise ValueError('Known account directory is full')
        rows = [vars(p) for p in sorted(profiles.values(), key=lambda p: p.user_id)]
        raw = json.dumps(rows, ensure_ascii=False, sort_keys=True).encode('utf-8')
        data = {'schema_version': 1, 'profiles': rows,
                'proof': hmac.new(bytes.fromhex(key), raw, hashlib.sha256).hexdigest()}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=self.path.parent,
                                             prefix='known-', suffix='.tmp', delete=False) as handle:
                temporary = Path(handle.name)
                json.dump(data, handle, ensure_ascii=False)
                handle.flush(); os.fsync(handle.fileno())
            os.chmod(temporary, 0o600)
            os.replace(temporary, self.path)
            os.chmod(self.path, 0o600)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)


class KeyringTokenStore:
    """The operating-system credential vault owns session secrets."""

    def __init__(self, config: Path):
        import keyring
        self.keyring = keyring
        self.account = "session:" + str(Path(config).resolve())

    def get(self) -> tuple[str, str] | None:
        try:
            data = self.keyring.get_password("PiriView Community accounts", self.account)
        except self.keyring.errors.KeyringError:
            return None
        if not data:
            return None
        try:
            record = json.loads(data)
            return record["access_token"], record["refresh_token"]
        except (KeyError, TypeError, ValueError):
            return None

    def put(self, access: str, refresh: str) -> None:
        try:
            self.keyring.set_password("PiriView Community accounts", self.account,
                                      json.dumps({"access_token": access, "refresh_token": refresh}))
        except self.keyring.errors.KeyringError:
            raise ValueError("Secure credential storage is unavailable on this computer.") from None

    def clear(self) -> None:
        try:
            self.keyring.delete_password("PiriView Community accounts", self.account)
        except self.keyring.errors.KeyringError:
            pass

    def offline_key(self) -> str | None:
        try:
            return self.keyring.get_password("PiriView Community offline proof", self.account)
        except self.keyring.errors.KeyringError:
            return None

    def put_offline_key(self, key: str) -> None:
        try:
            self.keyring.set_password("PiriView Community offline proof", self.account, key)
        except self.keyring.errors.KeyringError:
            raise ValueError("Secure credential storage is unavailable on this computer.") from None


class OnlineAuthenticationService:
    """Only account/profile information may pass through the Supabase client."""

    def __init__(self, state: SessionState, tokens, client=None, known_profiles=None,
                 client_factory=None, *, provider=None):
        if provider is None and client is None and client_factory is None:
            raise ValueError("Configure an independent account service first.")
        self.provider = provider
        self._client_factory = client_factory or (provider.client if provider else None)
        self.client = client if client is not None else self._client_factory()
        self.state = state
        self.tokens = tokens
        self.known_profiles = known_profiles or KnownProfiles(state.path.with_name('known_profiles.json'))
        self.current_profile: OnlineProfile | None = None
        self.offline = False
        self._pending_email = ""
        self._recovery_email = ""
        self._pending_profile_user = None
        self._pending_profile_response = None

    def _scope(self, identity):
        if self.provider is None:  # explicit in-memory client adapters
            return identity
        return account_identity(self.provider.namespace, identity)

    @property
    def offline_eligible(self) -> bool:
        return self._cached_profile() is not None

    def _session_proof(self, key, saved):
        """Keep directory verification separate from the current offline session."""
        if not key or not saved or len(saved) != 2 or not all(
                isinstance(value, str) and value for value in saved):
            return None
        try:
            secret = bytes.fromhex(key)
        except (ValueError, TypeError):
            return None
        if len(secret) != 32:
            return None
        service = self.provider.namespace if self.provider else "in-memory"
        context = json.dumps(["offline", service, *saved], separators=(",", ":")).encode()
        return hmac.new(secret, context, hashlib.sha256).hexdigest()

    def _cached_profile(self) -> OnlineProfile | None:
        saved = self.tokens.get()
        if not saved:
            return None
        return self.state.load(self._session_proof(self.tokens.offline_key(), saved))

    @property
    def current_user(self) -> UserIdentity | None:
        return self._scope(self.current_profile.identity) if self.current_profile else None

    def known_accounts(self) -> tuple[UserIdentity, ...]:
        """Public identities verified here previously; never exposes tokens."""
        profiles = {p.user_id: self._scope(p.identity) for p in self.known_profiles.load(self.tokens.offline_key())}
        if self.current_profile is not None:
            profiles[self.current_profile.user_id] = self._scope(self.current_profile.identity)
        return tuple(sorted(profiles.values(), key=lambda p: (p.username.casefold(), p.user_id)))

    def resolve_team_account(self, handle: str) -> UserIdentity | None:
        """Resolve an exact registered handle to its UUID, without their password."""
        if self.current_profile is None or self.offline or self._cached_profile() != self.current_profile:
            raise ValueError('Sign in online before adding a project team account.')
        candidate = str(handle or '').strip()
        if not candidate or len(candidate) > 254 or any(ord(c) < 32 for c in candidate):
            raise ValueError('Enter a username or email address.')
        if '@' not in candidate:
            normalize_username(candidate)
        try:
            rows = self.client.rpc('resolve_team_account', {'candidate': candidate}).execute().data
        except Exception as error:
            raise self._error(error) from None
        if not rows:
            return None
        if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
            raise ValueError('Account lookup returned an ambiguous profile.')
        row = rows[0]
        if set(row) != {'user_id', 'username', 'display_name'}:
            raise ValueError('Account lookup returned an invalid profile.')
        try:
            user_id = str(UUID(row['user_id']))
            if user_id != row['user_id'] or not row['display_name'].strip():
                raise ValueError('Invalid account profile')
            normalize_username(row['username'])
            return self._scope(UserIdentity(user_id, row['username']))
        except (TypeError, ValueError, KeyError) as error:
            raise ValueError('Account lookup returned an invalid profile.') from error

    def verified_invitation_recipient(self) -> tuple[UserIdentity, str]:
        """Check the current server session and confirmed email at acceptance time."""
        profile = self.current_profile
        credentials = self.tokens.get()
        if (profile is None or self.offline or self._cached_profile() != profile
                or not credentials):
            raise ValueError('Sign in online to accept a project invitation.')
        try:
            user = self.client.auth.get_user(credentials[0]).user
            if (user is None or str(user.id) != profile.user_id
                    or not user.email_confirmed_at or not user.email):
                raise ValueError('The signed-in account does not have a verified email.')
            return self._scope(profile.identity), user.email
        except ValueError:
            raise
        except Exception as error:
            raise self._error(error) from None

    def verify_known_account(self, name_or_email: str, password: str) -> UserIdentity:
        """Verify another profile with an isolated client, keeping the owner signed in."""
        if self.current_profile is None or self.offline or self._cached_profile() != self.current_profile:
            raise ValueError('Sign in online before verifying another account for the project team.')
        name = name_or_email.strip()
        if not name or not password:
            raise ValueError(INVALID_CREDENTIALS)
        try:
            client = self._client_factory()
            if '@' in name:
                response = client.auth.sign_in_with_password({'email': name, 'password': password})
            else:
                normalize_username(name)
                payload = client.functions.invoke('username-login',
                    {'headers': {'Authorization': ''},
                     'body': {'username': name, 'password': password}})
                if isinstance(payload, bytes):
                    payload = json.loads(payload)
                response = client.auth.set_session(payload['access_token'], payload['refresh_token'])
        except Exception as error:
            if isinstance(error, (httpx.TimeoutException, httpx.NetworkError, ConnectionError, OSError)):
                raise self._error(error) from None
            raise ValueError(INVALID_CREDENTIALS) from None
        session = response.session
        if not session or not session.access_token:
            raise ValueError('Verify this account’s email before adding it to the project team.')
        try:
            user = client.auth.get_user(session.access_token).user
            if user is None or not user.email_confirmed_at:
                raise ValueError('Verify this account’s email before adding it to the project team.')
            rows = (client.table('profiles').select('id,username,display_name')
                    .eq('id', user.id).execute().data)
            if not rows:
                raise ValueError('Complete this account’s profile by signing in normally first.')
            row = rows[0] if isinstance(rows, list) else rows
            profile = OnlineProfile(str(user.id), row['username'], row['display_name'], user.email)
            if profile.user_id == self.current_profile.user_id:
                raise ValueError('This account already owns the current project.')
            self.known_profiles.save_verified(profile, self.tokens.offline_key())
            return self._scope(profile.identity)
        except ValueError:
            raise
        except Exception as error:
            raise self._error(error) from None

    @staticmethod
    def _error(error: Exception, *, credentials=False) -> ValueError:
        if credentials:
            return ValueError(INVALID_CREDENTIALS)
        if isinstance(error, (httpx.TimeoutException, httpx.NetworkError, ConnectionError, OSError)):
            return AccountUnavailable("Cannot reach PiriView accounts. Check your internet connection.")
        return ValueError("The account request could not be completed. Please try again.")

    def _accept(self, response) -> UserIdentity:
        session = response.session
        if not session or not session.access_token or not session.refresh_token:
            raise ValueError("Verify your email before signing in.")
        try:
            user_response = self.client.auth.get_user(session.access_token)
            user = user_response.user
            if user is None or not user.email_confirmed_at:
                raise ValueError("Verify your email before signing in.")
            rows = (self.client.table("profiles").select("id,username,display_name")
                    .eq("id", user.id).execute().data)
            if not rows:
                self._pending_profile_user = user
                self._pending_profile_response = response
                raise ProfileRequired("Complete your existing PiriView account profile.")
            row = rows[0] if isinstance(rows, list) else rows
            profile = OnlineProfile(str(user.id), row["username"], row["display_name"], user.email)
            # A failed vault write must not grant offline eligibility.
            self.tokens.put(session.access_token, session.refresh_token)
            key = self.tokens.offline_key()
            if key is None:
                key = secrets.token_hex(32)
                self.tokens.put_offline_key(key)
            proof = self._session_proof(key, (session.access_token, session.refresh_token))
            if not proof:
                self.tokens.clear()
                raise ValueError("Check your secure credential store before signing in.")
            self.known_profiles.save_verified(profile, key)
            self.state.save_verified(profile, proof)
        except ValueError:
            raise
        except Exception as error:
            raise self._error(error) from None
        self.current_profile, self.offline = profile, False
        self._pending_profile_user = self._pending_profile_response = None
        return self._scope(profile.identity)

    def complete_profile(self, display_name: str, username: str) -> UserIdentity:
        user, response = self._pending_profile_user, self._pending_profile_response
        if user is None or response is None:
            raise ValueError("Sign in to your existing account first.")
        normalize_username(username)
        if not display_name.strip():
            raise ValueError("Enter your display name.")
        try:
            self.client.table("profiles").insert({
                "id": str(user.id), "username": username.strip(),
                "display_name": display_name.strip()}).execute()
        except Exception as error:
            raise self._error(error) from None
        return self._accept(response)

    def cancel_profile(self) -> None:
        self._pending_profile_user = self._pending_profile_response = None

    def sign_up(self, display_name: str, username: str, email: str, password: str) -> None:
        normalize_username(username)
        if not display_name.strip() or not email.strip() or len(password) < 8:
            raise ValueError("Enter your display name, email and a password of at least 8 characters.")
        try:
            self.client.auth.sign_up({"email": email.strip(), "password": password,
                "options": {"data": {"username": username.strip(), "display_name": display_name.strip()}}})
        except Exception as error:
            raise self._error(error) from None
        self._pending_email = email.strip()

    def verify_signup(self, code: str) -> UserIdentity:
        if not self._pending_email:
            raise ValueError("Start account creation first.")
        try:
            response = self.client.auth.verify_otp(
                {"email": self._pending_email, "token": code.strip(), "type": "email"})
        except Exception:
            raise ValueError("The verification code is invalid or expired.") from None
        return self._accept(response)

    def resend_verification(self) -> None:
        if not self._pending_email:
            raise ValueError("Start account creation first.")
        try:
            self.client.auth.resend({"type": "signup", "email": self._pending_email})
        except Exception as error:
            raise self._error(error) from None

    def sign_in(self, name_or_email: str, password: str) -> UserIdentity:
        name = name_or_email.strip()
        if not name or not password:
            raise ValueError(INVALID_CREDENTIALS)
        try:
            if "@" in name:
                response = self.client.auth.sign_in_with_password({"email": name, "password": password})
            else:
                normalize_username(name)
                payload = self.client.functions.invoke("username-login",
                    {"headers": {"Authorization": ""},
                     "body": {"username": name, "password": password}})
                if isinstance(payload, bytes):
                    payload = json.loads(payload)
                response = self.client.auth.set_session(payload["access_token"], payload["refresh_token"])
        except Exception as error:
            if isinstance(error, (httpx.TimeoutException, httpx.NetworkError, ConnectionError, OSError)):
                raise self._error(error) from None
            raise ValueError(INVALID_CREDENTIALS) from None
        return self._accept(response)

    def restore(self) -> str:
        """Return online, login or unavailable; never silently enter offline mode."""
        saved = self.tokens.get()
        if not saved:
            return "login"
        try:
            response = self.client.auth.set_session(*saved)
            self._accept(response)
            return "online"
        except Exception as error:
            if isinstance(error, AccountUnavailable) or isinstance(error, (
                    httpx.TimeoutException, httpx.NetworkError, ConnectionError, OSError)):
                return "unavailable"
            self.tokens.clear()
            return "login"

    def work_offline(self) -> UserIdentity:
        profile = self._cached_profile()
        if profile is None:
            raise ValueError("First authentication requires an internet connection.")
        self.current_profile, self.offline = profile, True
        return self._scope(profile.identity)

    def request_recovery(self, email: str) -> None:
        if not email.strip() or "@" not in email:
            raise ValueError("Enter your email address.")
        self._recovery_email = email.strip()
        try:
            self.client.auth.reset_password_email(self._recovery_email)
        except Exception as error:
            if isinstance(error, (httpx.TimeoutException, httpx.NetworkError, ConnectionError, OSError)):
                raise self._error(error) from None
        # Never distinguish a known from an unknown email address.

    def reset_password(self, code: str, password: str) -> None:
        if not self._recovery_email or len(password) < 8:
            raise ValueError("Enter a recovery code and a password of at least 8 characters.")
        try:
            self.client.auth.verify_otp(
                {"email": self._recovery_email, "token": code.strip(), "type": "recovery"})
            self.client.auth.update_user({"password": password})
        except Exception:
            raise ValueError("The recovery code is invalid or expired, or the password could not be changed.") from None
        # Password updates can invalidate the OTP session. Let the user sign in
        # with the new password rather than accepting its pre-update tokens.
        self._recovery_email = ""

    def sign_out(self) -> None:
        try:
            if not self.offline:
                self.client.auth.sign_out()
        except Exception:
            pass
        self.tokens.clear()
        self.current_profile, self.offline = None, False
        try:
            self.state.path.unlink(missing_ok=True)
        except OSError:
            # Offline use also requires the cleared vault session.
            pass
