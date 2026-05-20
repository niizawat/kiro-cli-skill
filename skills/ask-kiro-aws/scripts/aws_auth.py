#!/usr/bin/env python3
"""
AWS Authentication Helper - Detects auth method from ~/.aws/config and obtains
temporary credentials (AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, AWS_SESSION_TOKEN)
to pass to Kiro CLI.

Auth methods supported:
  - IAM Identity Center (SSO): sso_start_url / sso_session
  - IAM Role with MFA: role_arn + mfa_serial + source_profile
  - IAM Role without MFA: role_arn + source_profile
  - IAM User with MFA: mfa_serial (no role_arn)
  - IAM User static credentials: access keys in ~/.aws/credentials
  - credential_process: delegated to external tool

MFA token acquisition:
  - 1Password CLI (op) if available: user specifies item name via --op-item
  - Otherwise: outputs MFA_REQUIRED for caller to provide via --mfa-token

Output format (machine-readable):
  PROFILE:<name>
  REGION:<region>
  AUTH_TYPE:<type>
  STATUS:authenticated|failed|mfa_required|sso_login_required
  AWS_ACCESS_KEY_ID:<value>
  AWS_SECRET_ACCESS_KEY:<value>
  AWS_SESSION_TOKEN:<value>
  AWS_REGION:<value>
  EXPIRATION:<iso8601>

Usage:
    python3 aws_auth.py --profile <name> [--region <region>] [--op-item <name>] [--mfa-token <code>]
    python3 aws_auth.py --list-profiles
"""

import argparse
import configparser
import json
import os
import subprocess
import sys
from pathlib import Path

AWS_CONFIG_PATH = Path.home() / ".aws" / "config"


def load_aws_config():
    config = configparser.ConfigParser()
    config.read(AWS_CONFIG_PATH)
    return config


def get_section_name(config, profile_name):
    if profile_name == "default" and config.has_section("default"):
        return "default"
    section = f"profile {profile_name}"
    if config.has_section(section):
        return section
    if config.has_section(profile_name):
        return profile_name
    return None


def detect_auth_type(config, section):
    """Classify the authentication method from profile fields."""
    has_sso_session = config.has_option(section, "sso_session")
    has_sso_start_url = config.has_option(section, "sso_start_url")
    has_sso_account_id = config.has_option(section, "sso_account_id")
    has_credential_process = config.has_option(section, "credential_process")
    has_role_arn = config.has_option(section, "role_arn")
    has_mfa_serial = config.has_option(section, "mfa_serial")

    if has_credential_process:
        cred_process = config.get(section, "credential_process")
        if "aws-sso-util" in cred_process or "sso" in cred_process.lower():
            return "sso"
        return "credential-process"

    if has_sso_session or (has_sso_start_url and has_sso_account_id):
        return "sso"

    if has_role_arn:
        if has_mfa_serial:
            return "iam-role-mfa"
        return "iam-role"

    if has_mfa_serial:
        return "iam-user-mfa"

    return "iam-user-static"


def list_profiles():
    config = load_aws_config()
    profiles = []
    for section in config.sections():
        name = section.replace("profile ", "") if section.startswith("profile ") else section
        auth_type = detect_auth_type(config, section)
        region = config.get(section, "region", fallback="-")
        profiles.append((name, auth_type, region))

    print("PROFILES:")
    for name, auth_type, region in profiles:
        print(f"  {name:<20} auth={auth_type:<22} region={region}")


def check_credentials_valid(profile, region=None):
    """Check if current credentials are valid via sts get-caller-identity."""
    cmd = ["aws", "sts", "get-caller-identity", "--profile", profile, "--output", "json"]
    if region:
        cmd.extend(["--region", region])
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        if result.returncode == 0:
            return json.loads(result.stdout)
    except (subprocess.TimeoutExpired, json.JSONDecodeError):
        pass
    return None


def export_credentials(profile, region=None):
    """Export temporary credentials using aws configure export-credentials."""
    cmd = ["aws", "configure", "export-credentials", "--profile", profile, "--format", "env-no-export"]
    if region:
        cmd.extend(["--region", region])
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        if result.returncode == 0:
            creds = {}
            for line in result.stdout.strip().split("\n"):
                if "=" in line:
                    key, val = line.split("=", 1)
                    creds[key.strip()] = val.strip()
            if "AWS_ACCESS_KEY_ID" in creds:
                return creds
    except subprocess.TimeoutExpired:
        pass
    return None


def get_mfa_token(op_item=None, mfa_token=None):
    """Get MFA token. Priority: explicit --mfa-token > 1Password CLI."""
    if mfa_token:
        return mfa_token

    if not op_item:
        return None

    if subprocess.run(["which", "op"], capture_output=True).returncode != 0:
        return None

    try:
        result = subprocess.run(
            ["op", "item", "get", op_item, "--otp"],
            capture_output=True, text=True, timeout=15
        )
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()
    except subprocess.TimeoutExpired:
        pass
    return None


def output_credentials(creds, region):
    """Print credentials in machine-readable format."""
    print(f"AWS_ACCESS_KEY_ID:{creds.get('AWS_ACCESS_KEY_ID', '')}")
    print(f"AWS_SECRET_ACCESS_KEY:{creds.get('AWS_SECRET_ACCESS_KEY', '')}")
    print(f"AWS_SESSION_TOKEN:{creds.get('AWS_SESSION_TOKEN', '')}")
    if region:
        print(f"AWS_REGION:{region}")
    exp = creds.get("AWS_CREDENTIAL_EXPIRATION", creds.get("EXPIRATION", ""))
    if exp:
        print(f"EXPIRATION:{exp}")


def handle_sso(profile, region, config, section, **kwargs):
    """IAM Identity Center authentication."""
    identity = check_credentials_valid(profile, region)
    if identity:
        creds = export_credentials(profile, region)
        if creds:
            print(f"STATUS:authenticated")
            print(f"ACCOUNT:{identity.get('Account', '')}")
            output_credentials(creds, region)
            return True

    # Need to login
    cmd = ["aws", "sso", "login", "--profile", profile]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if result.returncode != 0:
        print(f"STATUS:sso_login_required")
        print(f"INSTRUCTION:Run manually: aws sso login --profile {profile}")
        print(f"ERROR:{result.stderr.strip()}")
        return False

    creds = export_credentials(profile, region)
    if creds:
        print(f"STATUS:authenticated")
        output_credentials(creds, region)
        return True

    print(f"STATUS:failed")
    print(f"ERROR:SSO login succeeded but could not export credentials")
    return False


def handle_iam_role_mfa(profile, region, config, section, op_item=None, mfa_token=None, **kwargs):
    """IAM Role assumption with MFA."""
    role_arn = config.get(section, "role_arn")
    mfa_serial = config.get(section, "mfa_serial")
    source_profile = config.get(section, "source_profile", fallback=None)

    # Check if cached role credentials are still valid
    identity = check_credentials_valid(profile, region)
    if identity:
        creds = export_credentials(profile, region)
        if creds:
            print(f"STATUS:authenticated")
            print(f"ACCOUNT:{identity.get('Account', '')}")
            output_credentials(creds, region)
            return True

    # Need MFA token
    token = get_mfa_token(op_item=op_item, mfa_token=mfa_token)
    if not token:
        print(f"STATUS:mfa_required")
        print(f"MFA_SERIAL:{mfa_serial}")
        if op_item:
            print(f"INSTRUCTION:Could not get OTP from 1Password item '{op_item}'. Provide --mfa-token manually.")
        else:
            print(f"INSTRUCTION:MFA token required. Re-run with --mfa-token <code> or --op-item <1password_item_name>")
        return False

    cmd = [
        "aws", "sts", "assume-role",
        "--role-arn", role_arn,
        "--role-session-name", f"kiro-{profile}",
        "--serial-number", mfa_serial,
        "--token-code", token,
        "--output", "json",
    ]
    if source_profile:
        cmd.extend(["--profile", source_profile])
    if region:
        cmd.extend(["--region", region])

    result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if result.returncode != 0:
        print(f"STATUS:failed")
        print(f"ERROR:{result.stderr.strip()}")
        return False

    data = json.loads(result.stdout)["Credentials"]
    print(f"STATUS:authenticated")
    creds = {
        "AWS_ACCESS_KEY_ID": data["AccessKeyId"],
        "AWS_SECRET_ACCESS_KEY": data["SecretAccessKey"],
        "AWS_SESSION_TOKEN": data["SessionToken"],
        "EXPIRATION": data["Expiration"],
    }
    output_credentials(creds, region)
    return True


def handle_iam_role(profile, region, config, section, **kwargs):
    """IAM Role assumption without MFA."""
    identity = check_credentials_valid(profile, region)
    if identity:
        creds = export_credentials(profile, region)
        if creds:
            print(f"STATUS:authenticated")
            print(f"ACCOUNT:{identity.get('Account', '')}")
            output_credentials(creds, region)
            return True

    # AWS CLI handles role assumption automatically via --profile
    role_arn = config.get(section, "role_arn")
    source_profile = config.get(section, "source_profile", fallback=None)

    cmd = [
        "aws", "sts", "assume-role",
        "--role-arn", role_arn,
        "--role-session-name", f"kiro-{profile}",
        "--output", "json",
    ]
    if source_profile:
        cmd.extend(["--profile", source_profile])
    if region:
        cmd.extend(["--region", region])

    result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if result.returncode != 0:
        print(f"STATUS:failed")
        print(f"ERROR:{result.stderr.strip()}")
        return False

    data = json.loads(result.stdout)["Credentials"]
    print(f"STATUS:authenticated")
    creds = {
        "AWS_ACCESS_KEY_ID": data["AccessKeyId"],
        "AWS_SECRET_ACCESS_KEY": data["SecretAccessKey"],
        "AWS_SESSION_TOKEN": data["SessionToken"],
        "EXPIRATION": data["Expiration"],
    }
    output_credentials(creds, region)
    return True


def handle_iam_user_mfa(profile, region, config, section, op_item=None, mfa_token=None, **kwargs):
    """IAM User with MFA - get session token."""
    mfa_serial = config.get(section, "mfa_serial")

    # Check if existing session token is valid
    identity = check_credentials_valid(profile, region)
    if identity:
        creds = export_credentials(profile, region)
        if creds and creds.get("AWS_SESSION_TOKEN"):
            print(f"STATUS:authenticated")
            print(f"ACCOUNT:{identity.get('Account', '')}")
            output_credentials(creds, region)
            return True

    token = get_mfa_token(op_item=op_item, mfa_token=mfa_token)
    if not token:
        print(f"STATUS:mfa_required")
        print(f"MFA_SERIAL:{mfa_serial}")
        if op_item:
            print(f"INSTRUCTION:Could not get OTP from 1Password item '{op_item}'. Provide --mfa-token manually.")
        else:
            print(f"INSTRUCTION:MFA token required. Re-run with --mfa-token <code> or --op-item <1password_item_name>")
        return False

    cmd = [
        "aws", "sts", "get-session-token",
        "--serial-number", mfa_serial,
        "--token-code", token,
        "--profile", profile,
        "--output", "json",
    ]
    if region:
        cmd.extend(["--region", region])

    result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if result.returncode != 0:
        print(f"STATUS:failed")
        print(f"ERROR:{result.stderr.strip()}")
        return False

    data = json.loads(result.stdout)["Credentials"]
    print(f"STATUS:authenticated")
    creds = {
        "AWS_ACCESS_KEY_ID": data["AccessKeyId"],
        "AWS_SECRET_ACCESS_KEY": data["SecretAccessKey"],
        "AWS_SESSION_TOKEN": data["SessionToken"],
        "EXPIRATION": data["Expiration"],
    }
    output_credentials(creds, region)
    return True


def handle_iam_user_static(profile, region, config, section, **kwargs):
    """IAM User with static credentials (access keys)."""
    identity = check_credentials_valid(profile, region)
    if identity:
        creds = export_credentials(profile, region)
        if creds:
            print(f"STATUS:authenticated")
            print(f"ACCOUNT:{identity.get('Account', '')}")
            output_credentials(creds, region)
            return True

    print(f"STATUS:failed")
    print(f"INSTRUCTION:No valid credentials. Configure with: aws configure --profile {profile}")
    return False


def handle_credential_process(profile, region, config, section, **kwargs):
    """credential_process managed authentication."""
    identity = check_credentials_valid(profile, region)
    if identity:
        creds = export_credentials(profile, region)
        if creds:
            print(f"STATUS:authenticated")
            print(f"ACCOUNT:{identity.get('Account', '')}")
            output_credentials(creds, region)
            return True

    print(f"STATUS:failed")
    cred_process = config.get(section, "credential_process")
    print(f"INSTRUCTION:credential_process failed: {cred_process}")
    return False


def authenticate(profile, region=None, op_item=None, mfa_token=None):
    config = load_aws_config()
    section = get_section_name(config, profile)

    if not section:
        print(f"STATUS:failed")
        print(f"ERROR:Profile '{profile}' not found in {AWS_CONFIG_PATH}")
        available = [s.replace("profile ", "") for s in config.sections()]
        print(f"AVAILABLE_PROFILES:{','.join(available)}")
        return False

    if not region:
        region = config.get(section, "region", fallback=None)

    auth_type = detect_auth_type(config, section)
    print(f"PROFILE:{profile}")
    print(f"REGION:{region or 'not set'}")
    print(f"AUTH_TYPE:{auth_type}")

    handlers = {
        "sso": handle_sso,
        "iam-role-mfa": handle_iam_role_mfa,
        "iam-role": handle_iam_role,
        "iam-user-mfa": handle_iam_user_mfa,
        "iam-user-static": handle_iam_user_static,
        "credential-process": handle_credential_process,
    }

    handler = handlers.get(auth_type, handle_iam_user_static)
    return handler(profile, region, config, section, op_item=op_item, mfa_token=mfa_token)


def main():
    parser = argparse.ArgumentParser(description="AWS Authentication Helper for Kiro CLI delegation")
    parser.add_argument("--profile", help="AWS profile name from ~/.aws/config")
    parser.add_argument("--region", default=None, help="AWS region override")
    parser.add_argument("--op-item", default=None,
                        help="1Password item name for MFA OTP retrieval (e.g., 'AWS')")
    parser.add_argument("--mfa-token", default=None,
                        help="MFA token code (if not using 1Password)")
    parser.add_argument("--list-profiles", action="store_true",
                        help="List available profiles with auth types")
    parser.add_argument("--check", action="store_true",
                        help="Only check if credentials are currently valid")
    args = parser.parse_args()

    if args.list_profiles:
        list_profiles()
        return

    if not args.profile:
        parser.error("--profile is required unless using --list-profiles")

    if args.check:
        identity = check_credentials_valid(args.profile, args.region)
        if identity:
            print(f"STATUS:valid")
            print(f"ACCOUNT:{identity.get('Account', '')}")
            print(f"ARN:{identity.get('Arn', '')}")
        else:
            print(f"STATUS:invalid")
        sys.exit(0 if identity else 1)
        return

    success = authenticate(args.profile, args.region, op_item=args.op_item, mfa_token=args.mfa_token)
    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()
