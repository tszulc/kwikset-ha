# Weiser APK endpoint inventory

Extracted from Retrofit declarations in Weiser Android 2.12.0-weiser (58), package `com.weiser.blewifi`.
APK SHA-256: `155659a70c35b0d078ae4d7be746792dd644e9718151ff3aba7dcb919723de03`.

This is a static route catalog, not evidence that a route works for a given lock or account. Paths use interface-specific base URLs. Some interfaces belong to an unrelated garage-door SDK. Dynamic routes require a URL supplied by the app. No account credentials, captured replies, PINs, or personal names are included.

Follow-up inspection traced the obfuscated `Lsi/i;` log GET/DELETE routes to the
garage-door history client, with a separate GDO base URL/authentication stack.
They are not established Halo lock log APIs. See the
[request-format findings](weiser-apk-request-formats.md#device-logs-are-a-gdo-sdk-route)
for the source trace, query parameters, and interpretation of the reported 403s.

142 declarations were extracted; 129 distinct method/path pairs were reported by the investigation. Repeated paths can have different bodies, base URLs, or parameters.

| Interface | Method | Path | Handler |
| --- | --- | --- | --- |
| `Lcom/spectrum/commonsdk/interfaces/rest/auth/AuthRestInterface;` | `POST` | `auth/logout` | `logout` |
| `Lcom/spectrum/commonsdk/interfaces/rest/auth/AuthRestInterface;` | `POST` | `auth/mfa/resend` | `sendMfa` |
| `Lcom/spectrum/commonsdk/interfaces/rest/auth/AuthRestInterface;` | `POST` | `auth/login` | `signIn` |
| `Lcom/spectrum/commonsdk/interfaces/rest/auth/AuthRestInterface;` | `POST` | `auth/mfa/verify` | `verifyMfa` |
| `Lcom/spectrum/commonsdk/interfaces/rest/auth/TokenRestInterface;` | `GET` | `handshake_user` | `handshakeUser` |
| `Lcom/spectrum/commonsdk/interfaces/rest/auth/TokenRestInterface;` | `POST` | `auth/token/refresh` | `refreshTokens` |
| `Lcom/spectrum/commonsdk/interfaces/rest/uploadimage/UploadImageRestInterface;` | `POST` | `(dynamic URL)` | `uploadImage` |
| `Lcom/spectrum/commonsdk/interfaces/rest/user/UserRestInterface;` | `PATCH` | `users/me/password` | `changePassword` |
| `Lcom/spectrum/commonsdk/interfaces/rest/user/UserRestInterface;` | `DELETE` | `users/me/inappnotifications/{id}` | `clearNotification` |
| `Lcom/spectrum/commonsdk/interfaces/rest/user/UserRestInterface;` | `DELETE` | `users/me/inappnotifications` | `clearNotifications` |
| `Lcom/spectrum/commonsdk/interfaces/rest/user/UserRestInterface;` | `POST` | `users/password/questions/confirm` | `confirmSecurityQuestion` |
| `Lcom/spectrum/commonsdk/interfaces/rest/user/UserRestInterface;` | `POST` | `users` | `createUser` |
| `Lcom/spectrum/commonsdk/interfaces/rest/user/UserRestInterface;` | `POST` | `federatedusers` | `createUserFederated` |
| `Lcom/spectrum/commonsdk/interfaces/rest/user/UserRestInterface;` | `DELETE` | `users/me` | `deleteUser` |
| `Lcom/spectrum/commonsdk/interfaces/rest/user/UserRestInterface;` | `PATCH` | `users/me` | `editUser` |
| `Lcom/spectrum/commonsdk/interfaces/rest/user/UserRestInterface;` | `PATCH` | `users/me/status` | `enableDisableUser` |
| `Lcom/spectrum/commonsdk/interfaces/rest/user/UserRestInterface;` | `POST` | `users/password/request` | `forgotPasswordRequestEmail` |
| `Lcom/spectrum/commonsdk/interfaces/rest/user/UserRestInterface;` | `POST` | `users/password/request` | `forgotPasswordRequestPhone` |
| `Lcom/spectrum/commonsdk/interfaces/rest/user/UserRestInterface;` | `POST` | `users/password/confirm` | `forgotPasswordReset` |
| `Lcom/spectrum/commonsdk/interfaces/rest/user/UserRestInterface;` | `POST` | `users/verificationcodes` | `generateVerificationEmailCode` |
| `Lcom/spectrum/commonsdk/interfaces/rest/user/UserRestInterface;` | `POST` | `users/verificationcodes` | `generateVerificationEmailCodeWithoutAuthentication` |
| `Lcom/spectrum/commonsdk/interfaces/rest/user/UserRestInterface;` | `POST` | `users/verificationcodes` | `generateVerificationPhoneCode` |
| `Lcom/spectrum/commonsdk/interfaces/rest/user/UserRestInterface;` | `POST` | `users/verificationcodes` | `generateVerificationPhoneCodeWithoutAuthentication` |
| `Lcom/spectrum/commonsdk/interfaces/rest/user/UserRestInterface;` | `GET` | `users/me/announcements` | `getAnnouncements` |
| `Lcom/spectrum/commonsdk/interfaces/rest/user/UserRestInterface;` | `GET` | `users/me/inappnotifications` | `getInAppNotifications` |
| `Lcom/spectrum/commonsdk/interfaces/rest/user/UserRestInterface;` | `GET` | `users/me/announcements/other` | `getPostLoginAnnouncement` |
| `Lcom/spectrum/commonsdk/interfaces/rest/user/UserRestInterface;` | `GET` | `users/me` | `getUser` |
| `Lcom/spectrum/commonsdk/interfaces/rest/user/UserRestInterface;` | `GET` | `users/me/homes` | `getUserHomes` |
| `Lcom/spectrum/commonsdk/interfaces/rest/user/UserRestInterface;` | `PATCH` | `users/notification` | `registerPushNotifications` |
| `Lcom/spectrum/commonsdk/interfaces/rest/user/UserRestInterface;` | `POST` | `users/password/questions/request` | `requestSecurityQuestions` |
| `Lcom/spectrum/commonsdk/interfaces/rest/user/UserRestInterface;` | `POST` | `users/me/v1/survey` | `sendFeedback` |
| `Lcom/spectrum/commonsdk/interfaces/rest/user/UserRestInterface;` | `PATCH` | `users/verificationcodes` | `verifyVerificationCode` |
| `Lcom/spectrum/commonsdk/interfaces/rest/user/UserRestInterface;` | `PATCH` | `users/verificationcodes` | `verifyVerificationCodeWithoutAuthentication` |
| `Lcom/spectrum/commonsdk/interfaces/rest/utility/UtilityRestInterface;` | `GET` | `country/codes` | `getCountryCodes` |
| `Lcom/spectrum/commonsdk/interfaces/rest/utility/UtilityRestInterface;` | `GET` | `googlehome/unlock/encryptionkey` | `getGoogleHomeUnlockUnlockKey` |
| `Lcom/spectrum/commonsdk/interfaces/rest/utility/UtilityRestInterface;` | `GET` | `announcement.json` | `getPreLoginAnnouncement` |
| `Lcom/spectrum/commonsdk/interfaces/rest/utility/UtilityRestInterface;` | `GET` | `timezone/encryptionkey` | `getTimezoneEncKey` |
| `Lcom/spectrum/commonsdk/interfaces/rest/utility/UtilityRestInterface;` | `POST` | `initbiometric` | `initBiometric` |
| `Lcom/spectrum/commonsdk/interfaces/rest/utility/UtilityRestInterface;` | `POST` | `registerbiometricdevice` | `registerBiometricDevice` |
| `Lcom/spectrum/commonsdk/interfaces/rest/utility/UtilityRestInterface;` | `POST` | `verifybiometric` | `verifyBiometric` |
| `Lcom/spectrum/gdosdk/cloud/api/device/DeviceRestApi;` | `POST` | `devices` | `addNewDevice` |
| `Lcom/spectrum/gdosdk/cloud/api/device/DeviceRestApi;` | `PUT` | `devices/{deviceId}/commands/auto-close-delay` | `commandAutoCloseDelay` |
| `Lcom/spectrum/gdosdk/cloud/api/device/DeviceRestApi;` | `PUT` | `devices/{deviceId}/commands/auto-close-time` | `commandAutoCloseTime` |
| `Lcom/spectrum/gdosdk/cloud/api/device/DeviceRestApi;` | `PUT` | `devices/{deviceId}/commands` | `commandDevice` |
| `Lcom/spectrum/gdosdk/cloud/api/device/DeviceRestApi;` | `PUT` | `devices/{deviceId}/commands/led` | `commandLed` |
| `Lcom/spectrum/gdosdk/cloud/api/device/DeviceRestApi;` | `PUT` | `devices/{deviceId}/commands/vacation-mode` | `commandVacationMode` |
| `Lcom/spectrum/gdosdk/cloud/api/device/DeviceRestApi;` | `DELETE` | `devices/{deviceId}/commands/factory-reset` | `deleteDeviceByCloudCommand` |
| `Lcom/spectrum/gdosdk/cloud/api/device/DeviceRestApi;` | `PUT` | `devices/{deviceId}/enable-wifi` | `enableWifiDevice` |
| `Lcom/spectrum/gdosdk/cloud/api/device/DeviceRestApi;` | `GET` | `hyperlinks` | `getAllHyperLinks` |
| `Lcom/spectrum/gdosdk/cloud/api/device/DeviceRestApi;` | `GET` | `homes/{homeId}/temporary-keys` | `getAllTempKeyInHome` |
| `Lcom/spectrum/gdosdk/cloud/api/device/DeviceRestApi;` | `GET` | `devices/{deviceId}` | `getDeviceById` |
| `Lcom/spectrum/gdosdk/cloud/api/device/DeviceRestApi;` | `GET` | `devices` | `getDeviceBySerialNumber` |
| `Lcom/spectrum/gdosdk/cloud/api/device/DeviceRestApi;` | `GET` | `devices/{deviceId}/temporary-key` | `getTemporaryKey` |
| `Lcom/spectrum/gdosdk/cloud/api/device/DeviceRestApi;` | `PUT` | `devices/{deviceId}/commands/reboot` | `reboot` |
| `Lcom/spectrum/gdosdk/cloud/api/device/DeviceRestApi;` | `PUT` | `devices/{deviceId}/commands/brightness` | `setBrightnessLevel` |
| `Lcom/spectrum/gdosdk/cloud/api/device/DeviceRestApi;` | `PUT` | `devices/{deviceId}/commands/light-duration` | `setLightDuration` |
| `Lcom/spectrum/gdosdk/cloud/api/device/DeviceRestApi;` | `GET` | `appsync/devices/{deviceId}` | `triggerAppsyncEventForGdoStatus` |
| `Lcom/spectrum/gdosdk/cloud/api/device/DeviceRestApi;` | `PUT` | `devices/{deviceId}` | `updateDevice` |
| `Lcom/spectrum/gdosdk/cloud/api/device/DeviceRestApi;` | `PUT` | `devices/{deviceId}/temporary-key` | `updateTemporaryKey` |
| `Lcom/spectrum/gdosdk/cloud/api/firmware/FirmwareRestApi;` | `GET` | `(dynamic URL)` | `downloadFirmwareBundle` |
| `Lcom/spectrum/gdosdk/cloud/api/firmware/FirmwareRestApi;` | `GET` | `firmwares/models/{modelNumber}/download` | `getFirmwareBundleDownloadInfo` |
| `Lcom/spectrum/gdosdk/cloud/api/firmware/FirmwareRestApi;` | `GET` | `firmwares/models/{modelNumber}` | `getLatestFirmwareVersion` |
| `Lcom/spectrum/gdosdk/cloud/api/halo/HaloRestApi;` | `DELETE` | `devices/{id}/googlehome/unlock/pin` | `deleteGoogleHomeUnlockPin` |
| `Lcom/spectrum/gdosdk/cloud/api/halo/HaloRestApi;` | `PATCH` | `devices/{id}/googlehome/unlock/pin` | `generateGoogleHomeUnlockPin` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `PATCH` | `devices/{id}/activate` | `activateDevice` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `POST` | `devices/{id}/securechannel/cloud` | `authenticateCloudApplication` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `POST` | `devices/{id}/securechannel/device` | `authenticateDevice` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `GET` | `devices/checkdevicename` | `checkLockNameExistInHome` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `GET` | `devices/{id}/otau` | `checkOtauAvailability` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `POST` | `devices/{id}/authenticate/cloud` | `cloudAuthToDevice` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `GET` | `.` | `cloudPing` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `POST` | `devices/{id}/accesscode` | `createAccessCode` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `POST` | `devices` | `createDeviceV1` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `POST` | `devices_v2` | `createDeviceV2` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `DELETE` | `devices/{id}/accesscode` | `deleteAccessCode` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `DELETE` | `devices/{id}` | `deleteDevice` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `DELETE` | `devices/{id}/fingerprint` | `deleteFingerprint` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `DELETE` | `devices/{id}/googlehome/unlock/pin` | `deleteGoogleHomeUnlockPin` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `POST` | `devices/{id}/authenticate/device` | `deviceAuthToCloud` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `PATCH` | `devices/{id}/status` | `deviceCommand` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `PATCH` | `devices/{id}/geofence/status` | `deviceCommandByGeofence` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `PATCH` | `devices/{id}/disabledoorstatus` | `disableDoorStatus` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `PATCH` | `devices/{id}/accesscode` | `editAccessCode` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `PATCH` | `devices/{id}` | `editDeviceV1` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `PATCH` | `devices_v2/{id}` | `editDeviceV2` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `PATCH` | `devices/{id}/fingerprint` | `editFingerprint` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `POST` | `devices/{id}/securebonding` | `enableTransparentBonding` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `GET` | `devices/{id}/authenticate/challenge` | `generateChallenge` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `PATCH` | `devices/{id}/googlehome/unlock/pin` | `generateGoogleHomeUnlockPin` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `GET` | `devices/{id}/accesscode/{token}` | `getAccessCodeMessageSyncStatus` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `GET` | `devices/{id}/otau/settings` | `getAutoOtauSetting` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `GET` | `devices/{id}/remoteaccesscodesixtyfour/{index}` | `getBlock64AccessCodeCrc` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `GET` | `devices/{id}/remoteaccesscodeeight/{index}` | `getBlock8AccessCodeCrc` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `GET` | `encryptionkey` | `getDeviceEncKey` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `GET` | `devices_v2/{id}/firmware` | `getDeviceFirmware` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `GET` | `devices/{id}/devicenotification` | `getDeviceNotifications` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `GET` | `devices/{id}/proofofstatus` | `getDeviceProofOfStatus` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `GET` | `devices/{id}` | `getDeviceV1` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `GET` | `devices_v2/{id}` | `getDeviceV2` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `GET` | `devices/{id}/fingerprint/{token}` | `getFingerprintMessageSyncStatus` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `GET` | `devices/{id}/otau/status` | `getOtauStatus` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `GET` | `devices/{id}/remoteaccesscode` | `getOverallAccessCodeCrc` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `GET` | `devices/{id}/remoteaccesscode/{index}` | `getSingleAccessCodeCrc` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `GET` | `devices/{id}/productsku` | `getSkuInfo` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `PATCH` | `devices/{id}/proxy/reporting` | `proxyLockState` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `PATCH` | `devices_v2/{id}/connection/status/ble` | `sendLastConnection` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `PATCH` | `devices/{id}/otau/settings` | `setAutoOtauSettings` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `PATCH` | `devices/{id}/brightness` | `setBrightnessLevel` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `PATCH` | `devices/{id}/audiostatus` | `setDeviceAudioStatus` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `PATCH` | `devices/{id}/autolock` | `setDeviceAutoLock` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `PATCH` | `devices/{id}/doubletapstatus` | `setDeviceDoubleTapLocking` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `PATCH` | `devices/{id}/ledstatus` | `setDeviceLed` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `PATCH` | `devices/{id}/securemode` | `setDeviceSecureMode` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `PATCH` | `devices/{id}/securescreenstatus` | `setDeviceSecureScreen` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `POST` | `devices/{id}/start-ota-update` | `startOtaUpdate` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `PATCH` | `devices/{id}/devicenotification` | `updateDeviceNotifications` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `PATCH` | `devices_v2/{id}/discriminatorinfo` | `updateMatterQRDiscriminatorInfo` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `PATCH` | `devices/{id}/thing-attributes` | `updateThingAttributes` |
| `Lcom/spectrum/sdk/interfaces/rest/device/DeviceRestInterface;` | `POST` | `devices/{id}/authenticate/cert` | `verifyDeviceCert` |
| `Lcom/spectrum/sdk/interfaces/rest/history/HistoryRestInterface;` | `DELETE` | `devices/{id}/history` | `deleteDeviceHistory` |
| `Lcom/spectrum/sdk/interfaces/rest/history/HistoryRestInterface;` | `DELETE` | `devices/{id}/history_v2` | `deleteDeviceHistoryV2` |
| `Lcom/spectrum/sdk/interfaces/rest/history/HistoryRestInterface;` | `GET` | `devices_v4/{id}/history_v4` | `getDeviceHistoryV4` |
| `Lcom/spectrum/sdk/interfaces/rest/history/HistoryRestInterface;` | `GET` | `devices_v4/{id}/history_v4` | `getLastDeviceHistory` |
| `Lcom/spectrum/sdk/interfaces/rest/history/HistoryRestInterface;` | `POST` | `devices/{id}/ble-telemetry` | `sendEventHistories` |
| `Lcom/spectrum/sdk/interfaces/rest/home/HomeRestInterface;` | `POST` | `homes` | `createHome` |
| `Lcom/spectrum/sdk/interfaces/rest/home/HomeRestInterface;` | `POST` | `homes/{id}/sharedusers` | `createHomeSharedUser` |
| `Lcom/spectrum/sdk/interfaces/rest/home/HomeRestInterface;` | `POST` | `homes/{id}/sharedusers_v2` | `createHomeSharedUserLAMAsAdmin` |
| `Lcom/spectrum/sdk/interfaces/rest/home/HomeRestInterface;` | `POST` | `homes/{id}/sharedusers_v2` | `createHomeSharedUserLAMAsMember` |
| `Lcom/spectrum/sdk/interfaces/rest/home/HomeRestInterface;` | `DELETE` | `homes/{id}` | `deleteHome` |
| `Lcom/spectrum/sdk/interfaces/rest/home/HomeRestInterface;` | `DELETE` | `homes/{id}/sharedusers/{email}` | `deleteHomeSharedUser` |
| `Lcom/spectrum/sdk/interfaces/rest/home/HomeRestInterface;` | `PATCH` | `homes/{id}` | `editHome` |
| `Lcom/spectrum/sdk/interfaces/rest/home/HomeRestInterface;` | `PATCH` | `homes/{id}/sharedusers/{email}` | `editHomeSharedUser` |
| `Lcom/spectrum/sdk/interfaces/rest/home/HomeRestInterface;` | `PATCH` | `homes/{id}/sharedusers_v2/{email}` | `editHomeSharedUserLAM` |
| `Lcom/spectrum/sdk/interfaces/rest/home/HomeRestInterface;` | `GET` | `homes/{id}/feature-flags/support-check` | `getHomeDevicesFeatureSupported` |
| `Lcom/spectrum/sdk/interfaces/rest/home/HomeRestInterface;` | `GET` | `homes_v2/{id}/devices` | `getHomeDevicesV2` |
| `Lcom/spectrum/sdk/interfaces/rest/home/HomeRestInterface;` | `GET` | `homes/{id}/history` | `getHomeHistoryV1` |
| `Lcom/spectrum/sdk/interfaces/rest/home/HomeRestInterface;` | `GET` | `homes/{id}/history_v2` | `getHomeHistoryV2` |
| `Lcom/spectrum/sdk/interfaces/rest/home/HomeRestInterface;` | `GET` | `homes/{id}/sharedusers` | `getHomeSharedUsers` |
| `Lcom/spectrum/sdk/interfaces/rest/home/HomeRestInterface;` | `GET` | `(dynamic URL)` | `getInstallationInstructionScripts` |
| `Lcom/spectrum/sdk/interfaces/rest/home/HomeRestInterface;` | `GET` | `devices_v2/utctime` | `getUtcTime` |
| `Lsi/i;` | `DELETE` | `logs/devices/{deviceId}` | `a` |
| `Lsi/i;` | `GET` | `logs/devices/{deviceId}` | `b` |
