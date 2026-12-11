#!/usr/bin/env bash
set -euo pipefail
umask 077
: "${IOS_DISTRIBUTION_P12:?Configure the base64 Apple Distribution certificate and key in Actions secrets}"
: "${IOS_DISTRIBUTION_PASSWORD:?Configure the password of the exported certificate}"
: "${IOS_ADHOC_PROFILE:?Configure the base64 ad hoc provisioning profile for the app}"
dir="$(mktemp -d "$RUNNER_TEMP/ukrytie-sign.XXXXXX")"
keychain="$dir/signing.keychain-db"
previous=()
while IFS= read -r path; do previous+=("$path"); done < <(security list-keychains -d user | sed -E 's/^[[:space:]]*"([^"]*)"$/\1/')
profile_path=""
cleanup() {
    security list-keychains -d user -s "${previous[@]}" >/dev/null || true
    security delete-keychain "$keychain" >/dev/null 2>&1 || true
    if [[ -n "$profile_path" ]]; then rm -f "$profile_path"; fi
    rm -rf "$dir"
}
trap cleanup EXIT
printf '%s' "$IOS_DISTRIBUTION_P12" | base64 -D >"$dir/cert.p12"
printf '%s' "$IOS_ADHOC_PROFILE" | base64 -D >"$dir/app.mobileprovision"
security cms -D -i "$dir/app.mobileprovision" >"$dir/profile.plist"
pass="$(openssl rand -hex 28)"
security create-keychain -p "$pass" "$keychain"
security set-keychain-settings -lut 1800 "$keychain"
security unlock-keychain -p "$pass" "$keychain"
security import "$dir/cert.p12" -k "$keychain" -P "$IOS_DISTRIBUTION_PASSWORD" -T /usr/bin/codesign >/dev/null
security set-key-partition-list -S apple-tool:,apple:,codesign: -s -k "$pass" "$keychain" >/dev/null
security list-keychains -d user -s "$keychain" "${previous[@]}"
unset IOS_DISTRIBUTION_P12 IOS_DISTRIBUTION_PASSWORD IOS_ADHOC_PROFILE pass
python3 - "$dir" "$keychain" <<'PY'
from datetime import datetime, timezone
import hashlib, plistlib, re, subprocess, sys, uuid
from pathlib import Path
d = Path(sys.argv[1])
p = plistlib.loads((d / 'profile.plist').read_bytes())
e = p['Entitlements']
if not p.get('ProvisionedDevices') or e.get('get-task-allow') or p['ExpirationDate'].replace(tzinfo=timezone.utc) <= datetime.now(timezone.utc):
    sys.exit('Use a current ad hoc distribution profile containing the test iPhone.')
team = p['TeamIdentifier'][0]
prefix, bundle = e['application-identifier'].split('.', 1)
if prefix not in p['ApplicationIdentifierPrefix'] or not re.fullmatch(r'[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+', bundle):
    sys.exit('The profile must have an explicit app identifier.')
identities = subprocess.check_output(['security','find-identity','-v','-p','codesigning',sys.argv[2]], text=True)
usable = set(re.findall(r'\b[0-9A-F]{40}\b', identities))
matches = [hashlib.sha1(cert).hexdigest().upper() for cert in p['DeveloperCertificates']]
signer = next((sha for sha in matches if sha in usable), None)
if not signer:
    sys.exit('The certificate and its signing key do not match the profile.')
profile = str(uuid.UUID(p['UUID'])).upper()
for name, value in dict(team=team, bundle=bundle, profile=profile, signer=signer).items():
    (d / name).write_text(value)
options = dict(method='release-testing', signingStyle='manual', teamID=team, signingCertificate=signer,
               provisioningProfiles={bundle:profile})
(d / 'ExportOptions.plist').write_bytes(plistlib.dumps(options))
PY
profiles="$HOME/Library/Developer/Xcode/UserData/Provisioning Profiles"
mkdir -p "$profiles"
installed="$profiles/$(cat "$dir/profile").mobileprovision"
if [[ ! -e "$installed" ]]; then
    cp "$dir/app.mobileprovision" "$installed"
    profile_path="$installed"
elif ! cmp -s "$installed" "$dir/app.mobileprovision"; then
    echo "A different provisioning profile uses the same UUID." >&2
    exit 1
fi
xcodebuild -quiet archive -project ios/Ukrytie.xcodeproj -scheme Ukrytie -configuration Release \
    -destination 'generic/platform=iOS' -archivePath "$dir/Ukrytie.xcarchive" \
    CODE_SIGN_STYLE=Manual DEVELOPMENT_TEAM="$(cat "$dir/team")" PRODUCT_BUNDLE_IDENTIFIER="$(cat "$dir/bundle")" \
    CODE_SIGN_IDENTITY="$(cat "$dir/signer")" PROVISIONING_PROFILE_SPECIFIER="$(cat "$dir/profile")"
xcodebuild -quiet -exportArchive -archivePath "$dir/Ukrytie.xcarchive" \
    -exportOptionsPlist "$dir/ExportOptions.plist" -exportPath "$dir/export"
unzip -q "$dir/export/Ukrytie.ipa" -d "$dir/verify"
codesign --verify --strict "$dir/verify/Payload/Ukrytie.app"
mkdir -p "$RUNNER_TEMP/ukrytie-device"
cp "$dir/export/Ukrytie.ipa" "$RUNNER_TEMP/ukrytie-device/Ukrytie.ipa"
