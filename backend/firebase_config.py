import firebase_admin
from firebase_admin import credentials, firestore
from google.cloud.firestore_v1.base_query import FieldFilter
import os
import hashlib
import secrets
import random
import string
from datetime import datetime, timedelta


def hash_password(password, salt=None):
    """Hash password bằng SHA-256 + salt."""
    if salt is None:
        salt = secrets.token_hex(16)
    hashed = hashlib.sha256((salt + password).encode()).hexdigest()
    return f"{salt}:{hashed}"


def verify_password(password, stored_hash):
    """Kiểm tra password khớp với hash đã lưu."""
    parts = stored_hash.split(':')
    if len(parts) != 2:
        return False
    salt, _ = parts
    return hash_password(password, salt) == stored_hash


class FirebaseService:
    def __init__(self):
        self.enabled = False
        # Ưu tiên 1: Environment variable (cho deploy)
        firebase_json = os.environ.get("FIREBASE_CREDENTIALS")
        # Ưu tiên 2: File local (cho dev)
        self.cred_path = os.path.join(os.path.dirname(__file__), "serviceAccountKey.json")

        try:
            if firebase_json:
                import json as _json
                cred_dict = _json.loads(firebase_json)
                self.cred = credentials.Certificate(cred_dict)
                self.app = firebase_admin.initialize_app(self.cred)
                self.db = firestore.client()
                self.enabled = True
                print("Firebase initialized from environment variable.")
                self._ensure_admin()
            elif os.path.exists(self.cred_path):
                self.cred = credentials.Certificate(self.cred_path)
                self.app = firebase_admin.initialize_app(self.cred)
                self.db = firestore.client()
                self.enabled = True
                print("Firebase initialized from serviceAccountKey.json.")
                self._ensure_admin()
            else:
                print(f"Firebase disabled: No credentials found.")
        except Exception as e:
            self.enabled = False
            print(f"Firebase initialization failed: {e}")

    def _ensure_admin(self):
        """Tạo tài khoản admin mặc định nếu chưa có."""
        if not self.enabled:
            return
        try:
            admins = list(self.db.collection('users').where(filter=FieldFilter('role', '==', 'admin')).limit(1).stream())
            if not admins:
                self.db.collection('users').document().set({
                    'mssv': 'admin',
                    'email': 'admin@system.local',
                    'name': 'Giảng viên Admin',
                    'role': 'admin',
                    'password_hash': hash_password('admin123'),
                    'faculty': 'Hệ thống',
                    'class_name': '',
                    'avatar': '',
                    'created_at': datetime.now(),
                    'is_active': True
                })
                print("[Auth] Default admin created: admin / admin123")
        except Exception as e:
            print(f"[Auth] Error creating default admin: {e}")

    # ═══════════════════════════════════════════════════════════════════════════
    # AUTH: Đăng ký / Đăng nhập / Quên mật khẩu
    # ═══════════════════════════════════════════════════════════════════════════

    def register_user(self, mssv, email, password, name, class_name=''):
        if not self.enabled:
            return {'error': 'Firebase chưa kết nối'}
        existing = list(self.db.collection('users').where(filter=FieldFilter('mssv', '==', mssv)).limit(1).stream())
        if existing:
            return {'error': 'MSSV đã tồn tại trong hệ thống'}
        existing_email = list(self.db.collection('users').where(filter=FieldFilter('email', '==', email)).limit(1).stream())
        if existing_email:
            return {'error': 'Email đã được sử dụng'}
        try:
            doc_ref = self.db.collection('users').document()
            doc_ref.set({
                'mssv': mssv,
                'email': email,
                'name': name,
                'role': 'student',
                'password_hash': hash_password(password),
                'class_name': class_name,
                'avatar': '',
                'created_at': datetime.now(),
                'is_active': True
            })
            return {'success': True, 'user_id': doc_ref.id, 'mssv': mssv}
        except Exception as e:
            return {'error': f'Lỗi đăng ký: {str(e)}'}

    def register_admin(self, msgv, email, password, name, faculty):
        """Đăng ký tài khoản admin (giảng viên)."""
        if not self.enabled:
            return {'error': 'Firebase chưa kết nối'}
        existing = list(self.db.collection('users').where(filter=FieldFilter('mssv', '==', msgv)).limit(1).stream())
        if existing:
            return {'error': 'Mã số giáo viên đã tồn tại trong hệ thống'}
        existing_email = list(self.db.collection('users').where(filter=FieldFilter('email', '==', email)).limit(1).stream())
        if existing_email:
            return {'error': 'Email đã được sử dụng'}
        try:
            doc_ref = self.db.collection('users').document()
            doc_ref.set({
                'mssv': msgv,
                'email': email,
                'name': name,
                'role': 'admin',
                'password_hash': hash_password(password),
                'faculty': faculty,
                'class_name': '',
                'avatar': '',
                'created_at': datetime.now(),
                'is_active': True
            })
            return {'success': True, 'user_id': doc_ref.id, 'msgv': msgv}
        except Exception as e:
            return {'error': f'Lỗi đăng ký admin: {str(e)}'}

    def login_user(self, mssv, password):
        if not self.enabled:
            return {'error': 'Firebase chưa kết nối'}
        try:
            docs = list(self.db.collection('users').where(filter=FieldFilter('mssv', '==', mssv)).limit(1).stream())
            if not docs:
                return {'error': 'MSSV không tồn tại'}
            user_data = docs[0].to_dict()
            user_data['id'] = docs[0].id
            if not user_data.get('is_active', True):
                return {'error': 'Tài khoản đã bị khóa'}
            if not verify_password(password, user_data.get('password_hash', '')):
                return {'error': 'Sai mật khẩu'}
            token = secrets.token_hex(32)
            self.db.collection('sessions').document(token).set({
                'user_id': user_data['id'],
                'mssv': user_data['mssv'],
                'role': user_data['role'],
                'created_at': datetime.now(),
                'expires_at': datetime.now() + timedelta(hours=24)
            })
            return {
                'success': True,
                'token': token,
                'user': {
                    'id': user_data['id'],
                    'mssv': user_data['mssv'],
                    'email': user_data.get('email', ''),
                    'name': user_data.get('name', ''),
                    'role': user_data['role'],
                    'faculty': user_data.get('faculty', ''),
                    'class_name': user_data.get('class_name', ''),
                    'avatar': user_data.get('avatar', '')
                }
            }
        except Exception as e:
            return {'error': f'Lỗi đăng nhập: {str(e)}'}

    def verify_token(self, token):
        if not self.enabled or not token:
            return None
        try:
            doc = self.db.collection('sessions').document(token).get()
            if not doc.exists:
                return None
            session = doc.to_dict()
            if session.get('expires_at') and session['expires_at'].replace(tzinfo=None) < datetime.now():
                self.db.collection('sessions').document(token).delete()
                return None
            user_docs = list(self.db.collection('users').where(filter=FieldFilter('mssv', '==', session['mssv'])).limit(1).stream())
            if not user_docs:
                return None
            user = user_docs[0].to_dict()
            user['id'] = user_docs[0].id
            return {
                'id': user['id'],
                'mssv': user['mssv'],
                'email': user.get('email', ''),
                'name': user.get('name', ''),
                'role': user['role'],
                'faculty': user.get('faculty', ''),
                'class_name': user.get('class_name', ''),
                'avatar': user.get('avatar', '')
            }
        except Exception as e:
            print(f"[Auth] Token verify error: {e}")
            return None

    def create_otp(self, email):
        if not self.enabled:
            return {'error': 'Firebase chưa kết nối'}
        try:
            users = list(self.db.collection('users').where(filter=FieldFilter('email', '==', email)).limit(1).stream())
            if not users:
                return {'error': 'Email không tồn tại trong hệ thống'}
            otp = ''.join(random.choices(string.digits, k=6))
            self.db.collection('otps').document(email).set({
                'otp': otp,
                'created_at': datetime.now(),
                'expires_at': datetime.now() + timedelta(minutes=10),
                'used': False
            })
            print(f"[OTP] Code for {email}: {otp}")
            return {'success': True, 'message': f'Mã OTP đã được tạo cho {email}'}
        except Exception as e:
            return {'error': str(e)}

    def verify_otp_and_reset(self, email, otp, new_password):
        if not self.enabled:
            return {'error': 'Firebase chưa kết nối'}
        try:
            otp_doc = self.db.collection('otps').document(email).get()
            if not otp_doc.exists:
                return {'error': 'Không tìm thấy OTP'}
            otp_data = otp_doc.to_dict()
            if otp_data.get('used'):
                return {'error': 'OTP đã sử dụng'}
            if otp_data.get('expires_at') and otp_data['expires_at'].replace(tzinfo=None) < datetime.now():
                return {'error': 'OTP đã hết hạn'}
            if otp_data.get('otp') != otp:
                return {'error': 'OTP không chính xác'}
            users = list(self.db.collection('users').where(filter=FieldFilter('email', '==', email)).limit(1).stream())
            if not users:
                return {'error': 'Không tìm thấy tài khoản'}
            self.db.collection('users').document(users[0].id).update({
                'password_hash': hash_password(new_password)
            })
            self.db.collection('otps').document(email).update({'used': True})
            return {'success': True, 'message': 'Đặt lại mật khẩu thành công'}
        except Exception as e:
            return {'error': str(e)}

    def logout(self, token):
        if not self.enabled:
            return
        try:
            self.db.collection('sessions').document(token).delete()
        except:
            pass

    # ═══════════════════════════════════════════════════════════════════════════
    # QUẢN LÝ LỚP HỌC
    # ═══════════════════════════════════════════════════════════════════════════

    def create_class(self, class_name, description=''):
        if not self.enabled:
            return {'error': 'Firebase chưa kết nối'}
        try:
            existing = list(self.db.collection('classes').where(filter=FieldFilter('name', '==', class_name)).limit(1).stream())
            if existing:
                return {'error': 'Tên lớp đã tồn tại'}
            doc_ref = self.db.collection('classes').document()
            doc_ref.set({
                'name': class_name,
                'description': description,
                'reference_image_url': '',     # legacy: ảnh chuẩn đầu tiên (tương thích ngược)
                'reference_image_path': '',    # legacy
                'reference_images': [],        # NEW: danh sách nhiều ảnh chuẩn [{name, url, path}]
                'created_at': datetime.now(),
                'updated_at': datetime.now()
            })
            return {'success': True, 'class_id': doc_ref.id, 'name': class_name}
        except Exception as e:
            return {'error': str(e)}

    def get_all_classes(self):
        if not self.enabled:
            return []
        try:
            docs = self.db.collection('classes').order_by('created_at', direction=firestore.Query.DESCENDING).stream()
            results = []
            for doc in docs:
                data = doc.to_dict()
                data['id'] = doc.id
                for key in ['created_at', 'updated_at']:
                    if key in data and data[key]:
                        try:
                            data[key] = data[key].isoformat()
                        except:
                            data[key] = str(data[key])
                results.append(data)
            return results
        except Exception as e:
            print(f"Error get_all_classes: {e}")
            return []

    def get_class(self, class_id):
        if not self.enabled:
            return None
        try:
            doc = self.db.collection('classes').document(class_id).get()
            if doc.exists:
                data = doc.to_dict()
                data['id'] = doc.id
                return data
            return None
        except:
            return None

    def update_class(self, class_id, update_data):
        if not self.enabled:
            return False
        try:
            update_data['updated_at'] = datetime.now()
            self.db.collection('classes').document(class_id).update(update_data)
            return True
        except:
            return False

    def delete_class(self, class_id):
        if not self.enabled:
            return False
        try:
            self.db.collection('classes').document(class_id).delete()
            return True
        except:
            return False

    # ═══════════════════════════════════════════════════════════════════════════
    # QUẢN LÝ SINH VIÊN (Admin)
    # ═══════════════════════════════════════════════════════════════════════════

    def get_all_students(self, class_name=None):
        if not self.enabled:
            return []
        try:
            query = self.db.collection('users').where(filter=FieldFilter('role', '==', 'student'))
            if class_name:
                query = query.where(filter=FieldFilter('class_name', '==', class_name))
            docs = query.stream()
            results = []
            for doc in docs:
                data = doc.to_dict()
                data['id'] = doc.id
                data.pop('password_hash', None)
                for key in ['created_at']:
                    if key in data and data[key]:
                        try:
                            data[key] = data[key].isoformat()
                        except:
                            data[key] = str(data[key])
                results.append(data)
            return results
        except Exception as e:
            print(f"Error get_all_students: {e}")
            return []

    def admin_reset_password(self, user_id, new_password):
        if not self.enabled:
            return {'error': 'Firebase chưa kết nối'}
        try:
            self.db.collection('users').document(user_id).update({
                'password_hash': hash_password(new_password)
            })
            return {'success': True}
        except Exception as e:
            return {'error': str(e)}

    def admin_update_student(self, user_id, update_data):
        if not self.enabled:
            return False
        try:
            update_data.pop('password_hash', None)
            update_data.pop('id', None)
            self.db.collection('users').document(user_id).update(update_data)
            return True
        except:
            return False

    def admin_delete_student(self, user_id):
        if not self.enabled:
            return False
        try:
            self.db.collection('users').document(user_id).delete()
            return True
        except:
            return False

    def update_profile(self, user_id, update_data):
        if not self.enabled:
            return False
        try:
            allowed = ['name', 'email', 'avatar', 'class_name', 'phone', 'faculty']
            safe_data = {k: v for k, v in update_data.items() if k in allowed and v is not None}
            if not safe_data:
                return True
            self.db.collection('users').document(user_id).update(safe_data)
            return True
        except:
            return False

    # ═══════════════════════════════════════════════════════════════════════════
    # SUBMISSIONS
    # ═══════════════════════════════════════════════════════════════════════════

    def save_result(self, student_id, result_data):
        if not self.enabled:
            return None
        try:
            doc_ref = self.db.collection('submissions').document()
            data = {
                'student_id': student_id,
                'class_name': result_data.get('class_name', ''),
                'timestamp': datetime.now(),
                'score': result_data.get('score'),
                'similarity': result_data.get('similarity'),
                'student_image_url': result_data.get('student_image_url'),
                'reference_image_url': result_data.get('reference_image_url'),
                'student_image_path': result_data.get('student_image_path'),
                'reference_image_path': result_data.get('reference_image_path'),
                'feedback': result_data.get('feedback'),
                'breakdown': result_data.get('breakdown', {}),
                'breakdown_detail': result_data.get('breakdown_detail', {}),
                'student_detections': result_data.get('student_detections', {}),
                'reference_detections': result_data.get('reference_detections', {})
            }
            # Lưu thêm metadata từ batch/matrix grading (nếu có)
            for extra_key in ['matched_ref_index', 'matched_ref_name', 'all_comparisons']:
                if extra_key in result_data:
                    data[extra_key] = result_data[extra_key]
            doc_ref.set(data)
            return doc_ref.id
        except Exception as e:
            print(f"Firestore Save Error: {e}")
            return None

    def get_submission(self, submission_id):
        if not self.enabled:
            return None
        try:
            doc = self.db.collection('submissions').document(submission_id).get()
            if doc.exists:
                data = doc.to_dict()
                data['id'] = doc.id
                return data
            return None
        except Exception as e:
            print(f"Firestore Get Error: {e}")
            return None

    def update_result(self, submission_id, update_data):
        if not self.enabled:
            return False
        try:
            update_data['regraded_at'] = datetime.now()
            self.db.collection('submissions').document(submission_id).update(update_data)
            return True
        except Exception as e:
            print(f"Firestore Update Error: {e}")
            return False

    def delete_submission(self, submission_id):
        if not self.enabled:
            return False
        try:
            self.db.collection('submissions').document(submission_id).delete()
            return True
        except Exception as e:
            print(f"Firestore Delete Error: {e}")
            return False

    def get_all_submissions(self, class_name=None):
        if not self.enabled:
            return []
        try:
            query = self.db.collection('submissions').order_by('timestamp', direction=firestore.Query.DESCENDING)
            docs = query.stream()
            results = []
            for doc in docs:
                data = doc.to_dict()
                data['id'] = doc.id
                if class_name and data.get('class_name') != class_name:
                    continue
                if 'timestamp' in data and data['timestamp']:
                    try:
                        data['timestamp'] = data['timestamp'].isoformat()
                    except AttributeError:
                        data['timestamp'] = str(data['timestamp'])
                results.append(data)
            return results
        except Exception as e:
            print(f"Error in get_all_submissions: {e}")
            return []

    def get_student_submissions(self, mssv, class_name=None):
        if not self.enabled:
            return []
        try:
            query = self.db.collection('submissions').where(filter=FieldFilter('student_id', '==', mssv)).order_by('timestamp', direction=firestore.Query.DESCENDING)
            docs = query.stream()
            results = []
            for doc in docs:
                data = doc.to_dict()
                data['id'] = doc.id
                if class_name and data.get('class_name') != class_name:
                    continue
                if 'timestamp' in data and data['timestamp']:
                    try:
                        data['timestamp'] = data['timestamp'].isoformat()
                    except:
                        data['timestamp'] = str(data['timestamp'])
                results.append(data)
            return results
        except Exception as e:
            print(f"Error get_student_submissions: {e}")
            return []

    # ═══════════════════════════════════════════════════════════════════════════
    # ANTI-CHEATING: Lưu & truy vấn fingerprint ảnh
    # ═══════════════════════════════════════════════════════════════════════════

    def save_image_fingerprint(self, submission_id, student_id, class_name, file_hash, phash):
        """Lưu fingerprint ảnh vào collection riêng để tra cứu nhanh."""
        if not self.enabled:
            return
        try:
            self.db.collection('image_fingerprints').document(submission_id).set({
                'submission_id': submission_id,
                'student_id': student_id,
                'class_name': class_name,
                'file_hash': file_hash,
                'phash': phash,
                'created_at': datetime.now()
            })
        except Exception as e:
            print(f"[AntiCheat] Error saving fingerprint: {e}")

    def get_class_fingerprints(self, class_name, exclude_student=None):
        """Lấy tất cả fingerprint của 1 lớp (để so sánh trùng lặp)."""
        if not self.enabled:
            return []
        try:
            query = self.db.collection('image_fingerprints').where(filter=FieldFilter('class_name', '==', class_name))
            docs = query.stream()
            results = []
            for doc in docs:
                data = doc.to_dict()
                if exclude_student and data.get('student_id') == exclude_student:
                    continue
                results.append(data)
            return results
        except Exception as e:
            print(f"[AntiCheat] Error getting fingerprints: {e}")
            return []

    def save_cheating_flag(self, submission_id, cheating_data):
        """Đánh dấu bài nộp có dấu hiệu gian lận."""
        if not self.enabled:
            return
        try:
            self.db.collection('submissions').document(submission_id).update({
                'cheating_flag': True,
                'cheating_detail': cheating_data
            })
        except Exception as e:
            print(f"[AntiCheat] Error saving cheating flag: {e}")

    def get_cheating_submissions(self, class_name=None):
        """Lấy danh sách bài nộp bị đánh dấu gian lận."""
        if not self.enabled:
            return []
        try:
            query = self.db.collection('submissions').where(filter=FieldFilter('cheating_flag', '==', True))
            docs = query.stream()
            results = []
            for doc in docs:
                data = doc.to_dict()
                data['id'] = doc.id
                if class_name and data.get('class_name') != class_name:
                    continue
                if 'timestamp' in data and data['timestamp']:
                    try:
                        data['timestamp'] = data['timestamp'].isoformat()
                    except:
                        data['timestamp'] = str(data['timestamp'])
                results.append(data)
            return results
        except Exception as e:
            print(f"[AntiCheat] Error getting cheating subs: {e}")
            return []


firebase_service = FirebaseService()
