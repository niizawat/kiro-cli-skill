#!/usr/bin/env python3
"""
AWS Authentication Helper - Automatically selects and executes the appropriate
authentication method based on ~/.aws/config profile configuration.

Reads the profile from ~/.aws/config, detects the auth type (SSO, MFA, credential_process),
and performs authentication. Outputs exported credentials or instructions.

Usage:
    python3 aws_auth.py --profile <name> [--region <region>]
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


def list_profiles(config):
    profiles = []
    for section in config.sections():
        name = section.replace("profile ", "") if section.startswith("profile ") else section
        if name == "default":
            name = "default"
        auth_type = detect_auth_type(config, section)
        region = config.get(section, "region", fallback="not set")
        profiles.append({"name": name, "auth_type": auth_type, "region": region})

    print("Available AWS profiles:\n")
    for p in profiles:
        print(f"  {p['name']:<20} type={p['auth_type']:<20} region={p['region']}")
    return profiles


def detect_auth_type(config, section):
    """Detect authentication type from profile configuration."""
    if config.has_option(section, "credential_process"):
        cred_process = config.get(section, "credential_process")
        if "aws-sso-util" in cred_process:
            return "sso-credential-process"
        if "granted" in cred_process:
            return "granted-credential-process"
        return "credential-process"

    if config.has_option(section, "sso_start_url") or config.has_option(section, "sso_account_id"):
        return "sso"

    if config.has_option(section, "role_arn"):
        if config.has_option(section, "mfa_serial"):
            return "assume-role-mfa"
        return "assume-role"

    if config.has_option(section, "mfa_serial"):
        return "mfa"

    return "static-or-default"


def get_section_name(config, profile_name):
    """Find the correct section name in config for a profile."""
    if profile_name == "default" and config.has_section("default"):
        return "default"
    section = f"profile {profile_name}"
    if config.has_section(section):
        return section
    if config.has_section(profile_name):
        return profile_name
    return None


def check_existing_credentials(profile, region=None):
    """Check if valid credentials already exist for this profile."""
    cmd = ["aws", "sts", "get-caller-identity", "--profile", profile]
    if region:
        cmd.extend(["--region", region])
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
    if result.returncode == 0:
        identity = json.loads(result.stdout)
        return identity
    return None


def authenticate_sso(profile, region, config, section):
    """Authenticate via AWS SSO login."""
    print(f"AUTH_TYPE:sso")
    print(f"ACTION:aws sso login --profile {profile}")

    identity = check_existing_credentials(profile, region)
    if identity:
        print(f"STATUS:already_authenticated")
        print(f"ACCOUNT:{identity.get('Account', 'unknown')}")
        print(f"ARN:{identity.get('Arn', 'unknown')}")
        return True

    cmd = ["aws", "sso", "login", "--profile", profile]
    if region:
        cmd.extend(["--region", region])
    print(f"STATUS:initiating_sso_login")
    print(f"COMMAND:{' '.join(cmd)}")
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if result.returncode == 0:
        print(f"STATUS:authenticated")
        return True
    else:
        print(f"STATUS:failed")
        print(f"ERROR:{result.stderr.strip()}")
        return False


def authenticate_sso_credential_process(profile, region, config, section):
    """Authenticate via credential_process (aws-sso-util or similar)."""
    print(f"AUTH_TYPE:sso-credential-process")

    identity = check_existing_credentials(profile, region)
    if identity:
        print(f"STATUS:already_authenticated")
        print(f"ACCOUNT:{identity.get('Account', 'unknown')}")
        print(f"ARN:{identity.get('Arn', 'unknown')}")
        return True

    print(f"ACTION:aws sso login --profile {profile}")
    cmd = ["aws", "sso", "login", "--profile", profile]
    if region:
        cmd.extend(["--region", region])
    print(f"STATUS:initiating_sso_login")
    print(f"COMMAND:{' '.join(cmd)}")
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if result.returncode == 0:
        print(f"STATUS:authenticated")
        return True
    else:
        print(f"STATUS:failed")
        print(f"ERROR:{result.stderr.strip()}")
        return False


def authenticate_assume_role_mfa(profile, region, config, section):
    """Authenticate via assume-role with MFA."""
    role_arn = config.get(section, "role_arn")
    mfa_serial = config.get(section, "mfa_serial")
    source_profile = config.get(section, "source_profile", fallback=None)

    print(f"AUTH_TYPE:assume-role-mfa")
    print(f"ROLE_ARN:{role_arn}")
    print(f"MFA_SERIAL:{mfa_serial}")
    if source_profile:
        print(f"SOURCE_PROFILE:{source_profile}")

    identity = check_existing_credentials(profile, region)
    if identity:
        print(f"STATUS:already_authenticated")
        print(f"ACCOUNT:{identity.get('Account', 'unknown')}")
        print(f"ARN:{identity.get('Arn', 'unknown')}")
        return True

    # Try to get MFA token from 1Password if available
    mfa_token = get_mfa_token()
    if mfa_token:
        print(f"STATUS:mfa_token_acquired")
        cmd = [
            "aws", "sts", "assume-role",
            "--role-arn", role_arn,
            "--role-session-name", f"kiro-{profile}",
            "--serial-number", mfa_serial,
            "--token-code", mfa_token,
        ]
        if source_profile:
            cmd.extend(["--profile", source_profile])
        if region:
            cmd.extend(["--region", region])

        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        if result.returncode == 0:
            creds = json.loads(result.stdout)["Credentials"]
            print(f"STATUS:authenticated")
            print(f"AWS_ACCESS_KEY_ID:{creds['AccessKeyId']}")
            print(f"AWS_SECRET_ACCESS_KEY:{creds['SecretAccessKey']}")
            print(f"AWS_SESSION_TOKEN:{creds['SessionToken']}")
            print(f"EXPIRATION:{creds['Expiration']}")
            return True
        else:
            print(f"STATUS:failed")
            print(f"ERROR:{result.stderr.strip()}")
            return False
    else:
        print(f"STATUS:mfa_token_required")
        print(f"INSTRUCTION:MFA token needed. Run: op item get \"AWS\" --otp")
        return False


def authenticate_mfa(profile, region, config, section):
    """Authenticate with MFA for session token."""
    mfa_serial = config.get(section, "mfa_serial")

    print(f"AUTH_TYPE:mfa")
    print(f"MFA_SERIAL:{mfa_serial}")

    identity = check_existing_credentials(profile, region)
    if identity:
        print(f"STATUS:already_authenticated")
        print(f"ACCOUNT:{identity.get('Account', 'unknown')}")
        print(f"ARN:{identity.get('Arn', 'unknown')}")
        return True

    mfa_token = get_mfa_token()
    if mfa_token:
        print(f"STATUS:mfa_token_acquired")
        cmd = [
            "aws", "sts", "get-session-token",
            "--serial-number", mfa_serial,
            "--token-code", mfa_token,
            "--profile", profile,
        ]
        if region:
            cmd.extend(["--region", region])

        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        if result.returncode == 0:
            creds = json.loads(result.stdout)["Credentials"]
            print(f"STATUS:authenticated")
            print(f"AWS_ACCESS_KEY_ID:{creds['AccessKeyId']}")
            print(f"AWS_SECRET_ACCESS_KEY:{creds['SecretAccessKey']}")
            print(f"AWS_SESSION_TOKEN:{creds['SessionToken']}")
            print(f"EXPIRATION:{creds['Expiration']}")
            return True
        else:
            print(f"STATUS:failed")
            print(f"ERROR:{result.stderr.strip()}")
            return False
    else:
        print(f"STATUS:mfa_token_required")
        print(f"INSTRUCTION:MFA token needed. Run: op item get \"AWS\" --otp")
        return False


def authenticate_credential_process(profile, region, config, section):
    """Authenticate via generic credential_process."""
    cred_process = config.get(section, "credential_process")
    print(f"AUTH_TYPE:credential-process")
    print(f"CREDENTIAL_PROCESS:{cred_process}")

    identity = check_existing_credentials(profile, region)
    if identity:
        print(f"STATUS:already_authenticated")
        print(f"ACCOUNT:{identity.get('Account', 'unknown')}")
        print(f"ARN:{identity.get('Arn', 'unknown')}")
        return True

    print(f"STATUS:credential_process_configured")
    print(f"INSTRUCTION:Credentials managed by credential_process. Use --profile {profile} with AWS commands.")
    return True


def authenticate_static(profile, region, config, section):
    """Profile with static credentials or environment-based auth."""
    print(f"AUTH_TYPE:static-or-default")

    identity = check_existing_credentials(profile, region)
    if identity:
        print(f"STATUS:already_authenticated")
        print(f"ACCOUNT:{identity.get('Account', 'unknown')}")
        print(f"ARN:{identity.get('Arn', 'unknown')}")
        return True

    print(f"STATUS:no_credentials")
    print(f"INSTRUCTION:No credentials found. Configure with: aws configure --profile {profile}")
    return False


def get_mfa_token():
    """Try to get MFA token from 1Password CLI."""
    if not subprocess.run(["which", "op"], capture_output=True).returncode == 0:
        return None

    result = subprocess.run(
        ["op", "item", "get", "AWS", "--otp"],
        capture_output=True, text=True, timeout=15
    )
    if result.returncode == 0:
        return result.stdout.strip()
    return None


def authenticate(profile, region=None):
    """Main authentication dispatcher."""
    config = load_aws_config()
    section = get_section_name(config, profile)

    if not section:
        print(f"ERROR:Profile '{profile}' not found in {AWS_CONFIG_PATH}")
        print(f"AVAILABLE_PROFILES:{','.join(s.replace('profile ', '') for s in config.sections())}")
        return False

    if not region:
        region = config.get(section, "region", fallback=None)

    auth_type = detect_auth_type(config, section)
    print(f"PROFILE:{profile}")
    print(f"REGION:{region or 'not set'}")

    handlers = {
        "sso": authenticate_sso,
        "sso-credential-process": authenticate_sso_credential_process,
        "assume-role-mfa": authenticate_assume_role_mfa,
        "assume-role": authenticate_static,
        "mfa": authenticate_mfa,
        "credential-process": authenticate_credential_process,
        "granted-credential-process": authenticate_credential_process,
        "static-or-default": authenticate_static,
    }

    handler = handlers.get(auth_type, authenticate_static)
    return handler(profile, region, config, section)


def main():
    parser = argparse.ArgumentParser(description="AWS Authentication Helper")
    parser.add_argument("--profile", help="AWS profile name")
    parser.add_argument("--region", default=None, help="AWS region override")
    parser.add_argument("--list-profiles", action="store_true", help="List available profiles")
    parser.add_argument("--check", action="store_true", help="Check if credentials are valid")
    args = parser.parse_args()

    if args.list_profiles:
        config = load_aws_config()
        list_profiles(config)
        return

    if not args.profile:
        parser.error("--profile is required unless using --list-profiles")

    if args.check:
        identity = check_existing_credentials(args.profile, args.region)
        if identity:
            print(f"STATUS:valid")
            print(f"ACCOUNT:{identity.get('Account', 'unknown')}")
            print(f"ARN:{identity.get('Arn', 'unknown')}")
        else:
            print(f"STATUS:invalid")
        return

    success = authenticate(args.profile, args.region)
    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()
