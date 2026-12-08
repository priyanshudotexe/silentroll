package dev.silentroll.app

import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.security.KeyPairGenerator
import java.security.KeyStore
import java.security.PrivateKey
import java.security.Signature
import java.security.spec.ECGenParameterSpec

/**
 * The device-binding key. It is generated inside Android Keystore (hardware-backed where
 * available) and can never be exported, so a student cannot copy their identity to a
 * second phone. The server stores the public key at registration and checks every request.
 */
object DeviceIdentity {
    private const val ALIAS = "silentroll_device"

    private fun keyStore() = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }

    /** Creates the key if needed and returns the X.509 SubjectPublicKeyInfo, base64. */
    fun publicKeyDerB64(): String {
        val ks = keyStore()
        if (!ks.containsAlias(ALIAS)) {
            val gen = KeyPairGenerator.getInstance(KeyProperties.KEY_ALGORITHM_EC, "AndroidKeyStore")
            gen.initialize(
                KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_SIGN)
                    .setAlgorithmParameterSpec(ECGenParameterSpec("secp256r1"))
                    .setDigests(KeyProperties.DIGEST_SHA256)
                    .build()
            )
            gen.generateKeyPair()
        }
        val cert = ks.getCertificate(ALIAS)
        return Base64.encodeToString(cert.publicKey.encoded, Base64.NO_WRAP)
    }

    /** Deletes the key, e.g. when the admin resets this student's device. */
    fun reset() = keyStore().deleteEntry(ALIAS)

    /** ECDSA-P256-SHA256 signature (DER), base64 — what the server verifies. */
    fun sign(body: ByteArray): String {
        val key = keyStore().getKey(ALIAS, null) as PrivateKey
        val s = Signature.getInstance("SHA256withECDSA")
        s.initSign(key)
        s.update(body)
        return Base64.encodeToString(s.sign(), Base64.NO_WRAP)
    }
}
