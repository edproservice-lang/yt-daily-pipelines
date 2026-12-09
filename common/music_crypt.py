import base64
import glob
import os
import sys
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

def get_fernet() -> Fernet:
    password = os.environ.get("MUSIC_KEY")
    if not password:
        print("Error: MUSIC_KEY environment variable is missing.", file=sys.stderr)
        sys.exit(2)
    salt = b"yt-actions-music-v1"
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=200000,
    )
    key = base64.urlsafe_b64encode(kdf.derive(password.encode("utf-8")))
    return Fernet(key)

def encrypt_dir(src_dir: str, dst_dir: str):
    f = get_fernet()
    os.makedirs(dst_dir, exist_ok=True)
    
    mp3_files = glob.glob(os.path.join(src_dir, "*.mp3"))
    count_encrypted = 0
    for filepath in sorted(mp3_files):
        filename = os.path.basename(filepath)
        dst_filename = f"{filename}.enc"
        dst_path = os.path.join(dst_dir, dst_filename)
        if os.path.exists(dst_path):
            continue
        with open(filepath, "rb") as f_in:
            data = f_in.read()
        encrypted_data = f.encrypt(data)
        with open(dst_path, "wb") as f_out:
            f_out.write(encrypted_data)
        count_encrypted += 1
    
    src_log = os.path.join(src_dir, "used.log")
    dst_log = os.path.join(dst_dir, "used.log")
    if os.path.exists(src_log) and not os.path.exists(dst_log):
        with open(src_log, "rb") as f_in:
            log_data = f_in.read()
        with open(dst_log, "wb") as f_out:
            f_out.write(log_data)
            
    print(f"Encrypted {count_encrypted} new files")

def decrypt_dir(enc_dir: str, out_dir: str):
    f = get_fernet()
    os.makedirs(out_dir, exist_ok=True)
    
    enc_files = glob.glob(os.path.join(enc_dir, "*.mp3.enc"))
    count_decrypted = 0
    for filepath in sorted(enc_files):
        filename = os.path.basename(filepath)
        out_filename = filename[:-4]
        out_path = os.path.join(out_dir, out_filename)
        
        with open(filepath, "rb") as f_in:
            encrypted_data = f_in.read()
        try:
            decrypted_data = f.decrypt(encrypted_data)
        except Exception as e:
            print(f"Error decrypting {filename}: {e}", file=sys.stderr)
            continue
        with open(out_path, "wb") as f_out:
            f_out.write(decrypted_data)
        count_decrypted += 1
        
    print(f"Decrypted {count_decrypted} files")

if __name__ == "__main__":
    if len(sys.argv) == 4:
        action = sys.argv[1]
        src = sys.argv[2]
        dst = sys.argv[3]
        if action == "encrypt":
            encrypt_dir(src, dst)
        elif action == "decrypt":
            decrypt_dir(src, dst)
        else:
            print("Unknown action. Use encrypt or decrypt.", file=sys.stderr)
            sys.exit(1)
    else:
        print("Usage: python common/music_crypt.py encrypt SRC DST | decrypt ENC OUT", file=sys.stderr)
        sys.exit(1)
