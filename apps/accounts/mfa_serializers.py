"""Serializers for the MFA endpoints."""
from rest_framework import serializers


class MFASetupSerializer(serializers.Serializer):
    password = serializers.CharField(write_only=True, style={'input_type': 'password'}, max_length=128)


class MFAActivateSerializer(serializers.Serializer):
    otp = serializers.CharField(max_length=8)


class MFADisableSerializer(serializers.Serializer):
    password = serializers.CharField(write_only=True, style={'input_type': 'password'}, max_length=128)
    otp = serializers.CharField(max_length=20, help_text='A TOTP code or a recovery code.')


class MFARegenerateSerializer(serializers.Serializer):
    password = serializers.CharField(write_only=True, style={'input_type': 'password'}, max_length=128)


class MFALoginVerifySerializer(serializers.Serializer):
    mfa_token = serializers.CharField()
    otp = serializers.CharField(required=False, allow_blank=True, max_length=8)
    recovery_code = serializers.CharField(required=False, allow_blank=True, max_length=20)

    def validate(self, attrs):
        otp = (attrs.get('otp') or '').strip()
        rec = (attrs.get('recovery_code') or '').strip()
        if bool(otp) == bool(rec):
            raise serializers.ValidationError("Provide either 'otp' or 'recovery_code'.")
        attrs['otp'] = otp or None
        attrs['recovery_code'] = rec or None
        return attrs
