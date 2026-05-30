from fastapi import FastAPI, File, UploadFile, HTTPException, Form, Header, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
import uvicorn
import shutil
import os
import sys
import json
from datetime import datetime
from typing import Optional

# Thêm backend/ vào sys.path
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
BACKEND_DIR = os.path.join(BASE_DIR, "backend")
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

# Dynamic base URL cho deploy
BASE_URL = os.environ.get("BASE_URL", "http://localhost:8080")

from processor import DSPProcessor
from utils import generate_pdf_report
from firebase_config import firebase_service
import time
from contextlib import asynccontextmanager

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: Load YOLO model
    print("[Lifespan] Starting up: Pre-loading YOLO model...")
    try:
        get_processor()
        print("[Lifespan] YOLO model pre-loaded successfully.")
    except Exception as e:
        print(f"[Lifespan] Error loading model on startup: {e}")
    yield
    # Shutdown: Clean up if needed
    print("[Lifespan] Shutting down...")

app = FastAPI(title="DSP AutoGrader API - Hệ thống Chấm bài Tự động", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/health")
async def health_check():
    """Endpoint cho Render health check."""
    return {"status": "ok", "timestamp": datetime.now().isoformat()}

MODEL_PATH = os.path.join(BASE_DIR, "models", "best.pt")
_processor = None

def get_processor():
    """Lazy load YOLO model - chỉ load khi cần, tránh timeout khi startup."""
    global _processor
    if _processor is None:
        print("[LazyLoad] Loading YOLO model...")
        _processor = DSPProcessor(MODEL_PATH)
        print("[LazyLoad] YOLO model loaded OK.")
    return _processor

UPLOAD_DIR = os.path.join(BACKEND_DIR, "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)

REPORTS_DIR = os.path.join(BACKEND_DIR, "reports")
os.makedirs(REPORTS_DIR, exist_ok=True)

FRONTEND_DIR = os.path.join(BASE_DIR, "frontend")


# ═══════════════════════════════════════════════════════════════════════════════
# HELPER: Lấy user từ token
# ═══════════════════════════════════════════════════════════════════════════════

def get_current_user(token: str):
    """Xác thực token, trả về user info."""
    if not token:
        return None
    # Bỏ prefix "Bearer " nếu có
    token = token.replace("Bearer ", "")
    return firebase_service.verify_token(token)


def require_admin(token: str):
    """Yêu cầu role admin."""
    user = get_current_user(token)
    if not user or user.get('role') != 'admin':
        raise HTTPException(status_code=403, detail="Chỉ Admin mới có quyền truy cập")
    return user


def require_auth(token: str):
    """Yêu cầu đăng nhập."""
    user = get_current_user(token)
    if not user:
        raise HTTPException(status_code=401, detail="Vui lòng đăng nhập")
    return user


# ═══════════════════════════════════════════════════════════════════════════════
# AUTH ENDPOINTS
# ═══════════════════════════════════════════════════════════════════════════════

@app.post("/auth/register", summary="Đăng ký tài khoản")
async def register(data: dict):
    mssv = data.get('mssv', '').strip()
    email = data.get('email', '').strip()
    password = data.get('password', '')
    name = data.get('name', '').strip()
    class_name = data.get('class_name', '').strip()

    if not mssv or not email or not password or not name:
        raise HTTPException(status_code=400, detail="Thiếu thông tin bắt buộc")
    if len(password) < 6:
        raise HTTPException(status_code=400, detail="Mật khẩu phải ít nhất 6 ký tự")

    result = firebase_service.register_user(mssv, email, password, name, class_name)
    if 'error' in result:
        raise HTTPException(status_code=400, detail=result['error'])
    return result


@app.post("/auth/login", summary="Đăng nhập")
async def login(data: dict):
    mssv = data.get('mssv', '').strip()
    password = data.get('password', '')
    if not mssv or not password:
        raise HTTPException(status_code=400, detail="Thiếu MSSV hoặc mật khẩu")
    result = firebase_service.login_user(mssv, password)
    if 'error' in result:
        raise HTTPException(status_code=401, detail=result['error'])
    return result


@app.get("/auth/me", summary="Lấy thông tin user hiện tại")
async def get_me(authorization: Optional[str] = Header(None)):
    user = get_current_user(authorization)
    if not user:
        raise HTTPException(status_code=401, detail="Token không hợp lệ")
    return user


@app.post("/auth/logout", summary="Đăng xuất")
async def logout(authorization: Optional[str] = Header(None)):
    if authorization:
        token = authorization.replace("Bearer ", "")
        firebase_service.logout(token)
    return {"success": True}


@app.post("/auth/forgot-password", summary="Quên mật khẩu - tạo OTP")
async def forgot_password(data: dict):
    email = data.get('email', '').strip()
    if not email:
        raise HTTPException(status_code=400, detail="Thiếu email")
    result = firebase_service.create_otp(email)
    if 'error' in result:
        raise HTTPException(status_code=400, detail=result['error'])
    return result


@app.post("/auth/reset-password", summary="Đặt lại mật khẩu bằng OTP")
async def reset_password(data: dict):
    email = data.get('email', '').strip()
    otp = data.get('otp', '').strip()
    new_password = data.get('new_password', '')
    if not email or not otp or not new_password:
        raise HTTPException(status_code=400, detail="Thiếu thông tin")
    if len(new_password) < 6:
        raise HTTPException(status_code=400, detail="Mật khẩu mới phải ít nhất 6 ký tự")
    result = firebase_service.verify_otp_and_reset(email, otp, new_password)
    if 'error' in result:
        raise HTTPException(status_code=400, detail=result['error'])
    return result


@app.post("/auth/update-profile", summary="Cập nhật profile")
async def update_profile(data: dict, authorization: Optional[str] = Header(None)):
    user = require_auth(authorization)
    ok = firebase_service.update_profile(user['id'], data)
    if not ok:
        raise HTTPException(status_code=500, detail="Lỗi cập nhật")
    return {"success": True}


@app.post("/auth/admin-register", summary="Đăng ký tài khoản Admin (Giảng viên)")
async def admin_register(data: dict):
    msgv = data.get('msgv', '').strip()
    email = data.get('email', '').strip()
    password = data.get('password', '')
    name = data.get('name', '').strip()
    faculty = data.get('faculty', '').strip()

    if not msgv or not email or not password or not name or not faculty:
        raise HTTPException(status_code=400, detail="Thiếu thông tin bắt buộc (MSGV, email, mật khẩu, tên, khoa)")
    if len(password) < 6:
        raise HTTPException(status_code=400, detail="Mật khẩu phải ít nhất 6 ký tự")

    result = firebase_service.register_admin(msgv, email, password, name, faculty)
    if 'error' in result:
        raise HTTPException(status_code=400, detail=result['error'])
    return result


# ═══════════════════════════════════════════════════════════════════════════════
# CLASS MANAGEMENT (Admin)
# ═══════════════════════════════════════════════════════════════════════════════

@app.get("/classes", summary="Lấy danh sách lớp học")
async def get_classes():
    """Trả về danh sách lớp. Đảm bảo mỗi lớp luôn có field reference_images
    (migrate legacy reference_image_url/path nếu cần)."""
    classes = firebase_service.get_all_classes() or []
    for c in classes:
        refs = list(c.get('reference_images') or [])
        legacy_url = c.get('reference_image_url')
        legacy_path = c.get('reference_image_path')
        if legacy_url and legacy_path and not any(r.get('path') == legacy_path for r in refs):
            refs.insert(0, {
                'name': os.path.basename(legacy_path),
                'url': legacy_url,
                'path': legacy_path
            })
        c['reference_images'] = refs
        c['reference_count'] = len(refs)
    return classes


@app.post("/admin/classes", summary="Tạo lớp học mới")
async def create_class(data: dict, authorization: Optional[str] = Header(None)):
    require_admin(authorization)
    name = data.get('name', '').strip()
    desc = data.get('description', '').strip()
    if not name:
        raise HTTPException(status_code=400, detail="Thiếu tên lớp")
    result = firebase_service.create_class(name, desc)
    if 'error' in result:
        raise HTTPException(status_code=400, detail=result['error'])
    return result


@app.put("/admin/classes/{class_id}", summary="Cập nhật lớp")
async def update_class(class_id: str, data: dict, authorization: Optional[str] = Header(None)):
    require_admin(authorization)
    ok = firebase_service.update_class(class_id, data)
    if not ok:
        raise HTTPException(status_code=500, detail="Lỗi cập nhật lớp")
    return {"success": True}


@app.delete("/admin/classes/{class_id}", summary="Xóa lớp")
async def delete_class(class_id: str, authorization: Optional[str] = Header(None)):
    require_admin(authorization)
    ok = firebase_service.delete_class(class_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Lỗi xóa lớp")
    return {"success": True}


@app.post("/admin/classes/{class_id}/reference", summary="Upload nhiều ảnh chuẩn cho lớp (APPEND)")
async def upload_reference(
    class_id: str,
    reference_files: list[UploadFile] = File(..., description="Danh sách 1 hoặc nhiều ảnh chuẩn"),
    replace: str = Form(default="false", description="true = thay toàn bộ, false = thêm vào danh sách"),
    authorization: Optional[str] = Header(None)
):
    """
    Upload 1 hoặc nhiều ảnh chuẩn cho lớp.
    - Mặc định: APPEND vào danh sách reference_images.
    - Nếu replace=true: xóa toàn bộ ảnh cũ rồi mới thêm.
    Đồng thời cập nhật reference_image_url/path = ảnh đầu tiên (để tương thích ngược).
    """
    require_admin(authorization)
    cls = firebase_service.get_class(class_id)
    if not cls:
        raise HTTPException(status_code=404, detail="Lớp không tồn tại")

    # Lấy danh sách hiện có
    existing_refs = cls.get('reference_images') or []
    # Migrate: nếu có ảnh chuẩn cũ (legacy) mà chưa có trong reference_images → thêm vào
    legacy_url = cls.get('reference_image_url')
    legacy_path = cls.get('reference_image_path')
    if legacy_url and legacy_path and not any(r.get('path') == legacy_path for r in existing_refs):
        existing_refs.insert(0, {
            'name': os.path.basename(legacy_path),
            'url': legacy_url,
            'path': legacy_path
        })

    if str(replace).lower() == 'true':
        existing_refs = []

    # Lưu các file mới
    new_refs = []
    for idx, rf in enumerate(reference_files):
        ts = datetime.now().strftime('%Y%m%d%H%M%S')
        ref_filename = f"ref_{class_id}_{ts}_{idx}_{rf.filename}"
        ref_path = os.path.join(UPLOAD_DIR, ref_filename)
        with open(ref_path, "wb") as buffer:
            shutil.copyfileobj(rf.file, buffer)
        new_refs.append({
            'name': rf.filename,
            'url': f"{BASE_URL}/uploads/{ref_filename}",
            'path': ref_path
        })

    all_refs = existing_refs + new_refs

    # Cập nhật DB: reference_images + legacy fields (= ảnh đầu tiên)
    update_data = {'reference_images': all_refs}
    if all_refs:
        update_data['reference_image_url'] = all_refs[0]['url']
        update_data['reference_image_path'] = all_refs[0]['path']
    else:
        update_data['reference_image_url'] = ''
        update_data['reference_image_path'] = ''

    firebase_service.update_class(class_id, update_data)
    return {
        "success": True,
        "added": len(new_refs),
        "total": len(all_refs),
        "reference_images": all_refs
    }


@app.delete("/admin/classes/{class_id}/reference/{ref_index}", summary="Xóa 1 ảnh chuẩn theo index")
async def delete_reference(
    class_id: str,
    ref_index: int,
    authorization: Optional[str] = Header(None)
):
    """Xóa 1 ảnh chuẩn khỏi danh sách reference_images theo vị trí (0-based)."""
    require_admin(authorization)
    cls = firebase_service.get_class(class_id)
    if not cls:
        raise HTTPException(status_code=404, detail="Lớp không tồn tại")

    refs = cls.get('reference_images') or []
    # Migrate legacy
    legacy_url = cls.get('reference_image_url')
    legacy_path = cls.get('reference_image_path')
    if legacy_url and legacy_path and not any(r.get('path') == legacy_path for r in refs):
        refs.insert(0, {'name': os.path.basename(legacy_path), 'url': legacy_url, 'path': legacy_path})

    if ref_index < 0 or ref_index >= len(refs):
        raise HTTPException(status_code=400, detail="Index ảnh chuẩn không hợp lệ")

    removed = refs.pop(ref_index)
    # Xóa file vật lý nếu có
    try:
        if removed.get('path') and os.path.exists(removed['path']):
            os.remove(removed['path'])
    except Exception as ex:
        print(f"[DeleteRef] Cannot remove file: {ex}")

    update_data = {'reference_images': refs}
    if refs:
        update_data['reference_image_url'] = refs[0]['url']
        update_data['reference_image_path'] = refs[0]['path']
    else:
        update_data['reference_image_url'] = ''
        update_data['reference_image_path'] = ''

    firebase_service.update_class(class_id, update_data)
    return {"success": True, "removed": removed, "remaining": len(refs)}


# ═══════════════════════════════════════════════════════════════════════════════
# STUDENT MANAGEMENT (Admin)
# ═══════════════════════════════════════════════════════════════════════════════

@app.get("/admin/students", summary="Lấy danh sách sinh viên")
async def get_students(class_name: Optional[str] = None, authorization: Optional[str] = Header(None)):
    require_admin(authorization)
    return firebase_service.get_all_students(class_name)


@app.put("/admin/students/{user_id}", summary="Cập nhật thông tin SV")
async def update_student(user_id: str, data: dict, authorization: Optional[str] = Header(None)):
    require_admin(authorization)
    ok = firebase_service.admin_update_student(user_id, data)
    if not ok:
        raise HTTPException(status_code=500, detail="Lỗi cập nhật")
    return {"success": True}


@app.delete("/admin/students/{user_id}", summary="Xóa sinh viên")
async def delete_student(user_id: str, authorization: Optional[str] = Header(None)):
    require_admin(authorization)
    ok = firebase_service.admin_delete_student(user_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Lỗi xóa")
    return {"success": True}


@app.post("/admin/students/{user_id}/reset-password", summary="Admin đặt lại mật khẩu SV")
async def admin_reset_pw(user_id: str, data: dict, authorization: Optional[str] = Header(None)):
    require_admin(authorization)
    new_pw = data.get('new_password', '')
    if len(new_pw) < 6:
        raise HTTPException(status_code=400, detail="Mật khẩu mới phải ít nhất 6 ký tự")
    result = firebase_service.admin_reset_password(user_id, new_pw)
    if 'error' in result:
        raise HTTPException(status_code=500, detail=result['error'])
    return result


# ═══════════════════════════════════════════════════════════════════════════════
# GRADING
# ═══════════════════════════════════════════════════════════════════════════════

@app.post("/grade")
async def grade_submission(
    student_file: UploadFile = File(..., description="Ảnh bài thi của sinh viên"),
    reference_file: Optional[UploadFile] = File(None, description="Ảnh chuẩn (nếu ko dùng ảnh lớp)"),
    student_id: str = Form(default="Sinh viên Demo"),
    class_id: str = Form(default=""),
    authorization: Optional[str] = Header(None)
):
    """
    Chấm điểm. Nếu class_id có → dùng ảnh chuẩn của lớp. Nếu không → dùng reference_file upload.
    """
    # Lưu ảnh sinh viên
    student_filename = f"student_{datetime.now().strftime('%Y%m%d%H%M%S')}_{student_file.filename}"
    student_path = os.path.join(UPLOAD_DIR, student_filename)
    with open(student_path, "wb") as buffer:
        shutil.copyfileobj(student_file.file, buffer)

    # Xác định ảnh chuẩn
    ref_path = None
    ref_filename = None
    class_name = ''
    refs = []  # Danh sách tất cả ảnh chuẩn (cho best-match)

    if class_id:
        cls = firebase_service.get_class(class_id)
        if not cls:
            raise HTTPException(status_code=400, detail="Lớp không tồn tại")
        refs = _collect_class_references(cls)
        if not refs:
            raise HTTPException(status_code=400, detail="Lớp chưa có ảnh chuẩn")
        class_name = cls.get('name', '')
    elif reference_file:
        ref_filename = f"reference_{datetime.now().strftime('%Y%m%d%H%M%S')}_{reference_file.filename}"
        ref_path = os.path.join(UPLOAD_DIR, ref_filename)
        with open(ref_path, "wb") as buffer:
            shutil.copyfileobj(reference_file.file, buffer)
        refs = [{'name': reference_file.filename, 'url': f"{BASE_URL}/uploads/{ref_filename}", 'path': ref_path}]
    else:
        raise HTTPException(status_code=400, detail="Cần chọn lớp hoặc upload ảnh chuẩn")

    try:
        processor = get_processor()

        # Best-match: so với TẤT CẢ ảnh chuẩn, chọn điểm cao nhất
        best_result = None
        best_score = -1
        best_ref = None
        all_comparisons = []

        start_time = time.time()
        print(f"[Grade] Starting grade process for student_id: {student_id}")

        for r_idx, ref in enumerate(refs):
            try:
                ref_start = time.time()
                cmp_res = processor.compare_and_grade(student_path, ref['path'])
                ref_time = time.time() - ref_start
                
                score = int(cmp_res.get('grading', {}).get('score', 0) or 0)
                print(f"  - Comparison with ref {r_idx} ({ref.get('name')}): score={score}, time={ref_time:.2f}s")
                
                all_comparisons.append({
                    'ref_index': r_idx,
                    'ref_name': ref.get('name', f'Ảnh chuẩn {r_idx+1}'),
                    'score': score
                })
                if score > best_score:
                    best_score = score
                    best_result = cmp_res
                    best_ref = ref
            except Exception as cmp_err:
                print(f"  - Error comparison with ref {r_idx}: {cmp_err}")
                all_comparisons.append({
                    'ref_index': r_idx,
                    'ref_name': ref.get('name', f'Ảnh chuẩn {r_idx+1}'),
                    'score': 0,
                    'error': str(cmp_err)
                })

        total_process_time = time.time() - start_time
        print(f"[Grade] Finished all comparisons. Total time: {total_process_time:.2f}s")

        if best_result is None:
            raise ValueError("Không thể so sánh với bất kỳ ảnh chuẩn nào")

        result = best_result
        ref_path = best_ref['path']
        ref_filename = os.path.basename(ref_path)
        result['student_image_url'] = f"{BASE_URL}/uploads/{student_filename}"
        result['reference_image_url'] = best_ref.get('url', f"{BASE_URL}/uploads/{ref_filename}")
        if len(refs) > 1:
            result['all_comparisons'] = all_comparisons
            result['matched_ref_name'] = best_ref.get('name', '')

        # Lấy MSSV từ token nếu có
        user = get_current_user(authorization) if authorization else None
        mssv = user['mssv'] if user else student_id

        # ── Anti-cheating: kiểm tra ảnh trùng lặp ──
        anti_cheat = {'is_duplicate': False, 'duplicate_type': None}
        if firebase_service.enabled and class_name:
            try:
                fingerprint = get_processor().compute_image_fingerprint(student_path)
                existing_fps = firebase_service.get_class_fingerprints(class_name, exclude_student=mssv)
                anti_cheat = get_processor().check_duplicate(student_path, existing_fps)
                result['anti_cheating'] = {
                    'is_duplicate': anti_cheat['is_duplicate'],
                    'duplicate_type': anti_cheat.get('duplicate_type'),
                    'matched_submissions': anti_cheat.get('matched_submissions', []),
                }
                if anti_cheat['is_duplicate']:
                    result['grading']['feedback'] += f" | ⚠️ CẢNH BÁO: Phát hiện ảnh {'giống hệt' if anti_cheat['duplicate_type'] == 'exact' else 'tương tự'} với bài nộp khác!"
            except Exception as ac_err:
                print(f"[AntiCheat] Error: {ac_err}")
                anti_cheat = {'is_duplicate': False}

        if firebase_service.enabled:
            submission_id = firebase_service.save_result(mssv, {
                'score': result['grading']['score'],
                'similarity': result['grading']['similarity'],
                'student_image_url': result['student_image_url'],
                'reference_image_url': result['reference_image_url'],
                'student_image_path': student_path,
                'reference_image_path': ref_path,
                'feedback': result['grading']['feedback'],
                'breakdown': result['grading'].get('breakdown', {}),
                'breakdown_detail': result['grading'].get('breakdown_detail', {}),
                'student_detections': result.get('student_detections', {}),
                'reference_detections': result.get('reference_detections', {}),
                'class_name': class_name
            })
            result['submission_id'] = submission_id

            # Lưu fingerprint & đánh dấu gian lận nếu có
            if submission_id:
                firebase_service.save_image_fingerprint(
                    submission_id, mssv, class_name,
                    anti_cheat.get('file_hash', ''),
                    anti_cheat.get('phash', '')
                )
                if anti_cheat.get('is_duplicate'):
                    firebase_service.save_cheating_flag(submission_id, {
                        'type': anti_cheat['duplicate_type'],
                        'matches': anti_cheat.get('matched_submissions', []),
                        'detected_at': datetime.now().isoformat()
                    })

        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/grade-batch")
async def grade_batch(
    student_files: list[UploadFile] = File(..., description="Nhiều ảnh bài thi"),
    class_id: str = Form(default=""),
    authorization: Optional[str] = Header(None)
):
    """
    Chấm điểm hàng loạt với logic Best-Match.
    - Lấy ALL ảnh chuẩn của lớp
    - Mỗi bài SV so với TẤT CẢ ảnh chuẩn
    - Chọn ảnh chuẩn cho điểm cao nhất
    """
    if not class_id:
        raise HTTPException(status_code=400, detail="Cần chọn lớp học")

    cls = firebase_service.get_class(class_id)
    if not cls:
        raise HTTPException(status_code=400, detail="Lớp không tồn tại")

    refs = _collect_class_references(cls)
    if not refs:
        raise HTTPException(status_code=400, detail="Lớp chưa có ảnh chuẩn nào")

    class_name = cls.get('name', '')
    user = get_current_user(authorization) if authorization else None
    mssv = user['mssv'] if user else 'unknown'
    processor = get_processor()

    results = []
    for idx, sf in enumerate(student_files):
        try:
            ts = datetime.now().strftime('%Y%m%d%H%M%S')
            student_filename = f"student_{ts}_{idx}_{sf.filename}"
            student_path = os.path.join(UPLOAD_DIR, student_filename)
            with open(student_path, "wb") as buffer:
                shutil.copyfileobj(sf.file, buffer)

            student_url = f"{BASE_URL}/uploads/{student_filename}"

            # So với TẤT CẢ ảnh chuẩn, chọn best match
            comparisons = []
            best_idx = -1
            best_score = -1
            print(f"[Batch] Grading file {idx+1}/{len(student_files)}: {sf.filename}")
            
            for r_idx, ref in enumerate(refs):
                try:
                    ref_start = time.time()
                    cmp_res = processor.compare_and_grade(student_path, ref['path'])
                    ref_time = time.time() - ref_start
                    
                    g = cmp_res.get('grading', {})
                    score = int(g.get('score', 0) or 0)
                    print(f"    - Ref {r_idx} result: score={score}, time={ref_time:.2f}s")
                    
                    comparisons.append({
                        'ref_index': r_idx,
                        'ref_name': ref.get('name', f'Ảnh chuẩn {r_idx+1}'),
                        'ref_url': ref.get('url', ''),
                        'score': score,
                        'breakdown': g.get('breakdown', {}),
                        'breakdown_detail': g.get('breakdown_detail', {}),
                        'feedback': g.get('feedback', ''),
                        'student_detections': cmp_res.get('student_detections', {}),
                        'reference_detections': cmp_res.get('reference_detections', {})
                    })
                    if score > best_score:
                        best_score = score
                        best_idx = r_idx
                except Exception as cmp_err:
                    print(f"    - Ref {r_idx} Error: {cmp_err}")
                    comparisons.append({
                        'ref_index': r_idx,
                        'ref_name': ref.get('name', f'Ảnh chuẩn {r_idx+1}'),
                        'ref_url': ref.get('url', ''),
                        'score': 0,
                        'error': str(cmp_err)
                    })

            best = comparisons[best_idx] if best_idx >= 0 else None

            # Anti-cheating
            anti_cheat = {'is_duplicate': False}
            if firebase_service.enabled and class_name:
                try:
                    existing_fps = firebase_service.get_class_fingerprints(class_name, exclude_student=mssv)
                    anti_cheat = processor.check_duplicate(student_path, existing_fps)
                except Exception as ac_err:
                    print(f"[AntiCheat-Batch] Error: {ac_err}")

            # Lưu submission với best match
            submission_id = None
            if firebase_service.enabled and best:
                ref_obj = refs[best['ref_index']]
                submission_id = firebase_service.save_result(mssv, {
                    'score': best['score'],
                    'similarity': best['score'],
                    'student_image_url': student_url,
                    'reference_image_url': ref_obj.get('url', ''),
                    'student_image_path': student_path,
                    'reference_image_path': ref_obj.get('path', ''),
                    'feedback': best.get('feedback', ''),
                    'breakdown': best.get('breakdown', {}),
                    'breakdown_detail': best.get('breakdown_detail', {}),
                    'student_detections': best.get('student_detections', {}),
                    'reference_detections': best.get('reference_detections', {}),
                    'class_name': class_name,
                    'matched_ref_index': best['ref_index'],
                    'matched_ref_name': best['ref_name'],
                    'all_comparisons': [{'ref_index': c['ref_index'], 'ref_name': c['ref_name'], 'score': c['score']} for c in comparisons],
                })
                if submission_id:
                    firebase_service.save_image_fingerprint(
                        submission_id, mssv, class_name,
                        anti_cheat.get('file_hash', ''),
                        anti_cheat.get('phash', '')
                    )
                    if anti_cheat.get('is_duplicate'):
                        firebase_service.save_cheating_flag(submission_id, {
                            'type': anti_cheat['duplicate_type'],
                            'matches': anti_cheat.get('matched_submissions', []),
                            'detected_at': datetime.now().isoformat()
                        })

            results.append({
                'status': 'ok',
                'filename': sf.filename,
                'student_image_url': student_url,
                'comparisons': comparisons,
                'best_match': best,
                'anti_cheating': {
                    'is_duplicate': anti_cheat.get('is_duplicate', False),
                    'duplicate_type': anti_cheat.get('duplicate_type'),
                    'matched_submissions': anti_cheat.get('matched_submissions', []),
                },
                'submission_id': submission_id
            })
        except Exception as e:
            results.append({'status': 'error', 'filename': sf.filename, 'error': str(e)})

    ok_items = [r for r in results if r['status'] == 'ok' and r.get('best_match')]
    avg_score = round(sum(r['best_match']['score'] for r in ok_items) / max(1, len(ok_items)), 1) if ok_items else 0

    return {
        'total': len(student_files),
        'success': sum(1 for r in results if r['status'] == 'ok'),
        'failed': sum(1 for r in results if r['status'] == 'error'),
        'avg_score': avg_score,
        'results': results
    }


# ═══════════════════════════════════════════════════════════════════════════════
# GRADING MATRIX (N bài SV × M ảnh chuẩn) — Best-Match
# ═══════════════════════════════════════════════════════════════════════════════

def _collect_class_references(cls: dict) -> list:
    """Trả về danh sách ảnh chuẩn của lớp [{name, url, path}, ...].
    Tương thích ngược và sửa lỗi đường dẫn Windows/Linux."""
    refs = list(cls.get('reference_images') or [])
    legacy_url = cls.get('reference_image_url')
    legacy_path = cls.get('reference_image_path')
    if legacy_url and legacy_path and not any(r.get('path') == legacy_path for r in refs):
        refs.insert(0, {
            'name': os.path.basename(legacy_path),
            'url': legacy_url,
            'path': legacy_path
        })
    
    # FIX: Chuyển đổi đường dẫn Windows -> Linux nếu cần
    fixed_refs = []
    for r in refs:
        p = r.get('path')
        if p:
            # Nếu path chứa dấu backslash (\) của Windows
            if "\\" in p:
                filename = os.path.basename(p.replace("\\", "/"))
            else:
                filename = os.path.basename(p)
            
            # Luôn dùng đường dẫn hiện tại của server
            current_local_path = os.path.join(UPLOAD_DIR, filename)
            r['path'] = current_local_path
            
            # Log cảnh báo nếu file không tồn tại
            if not os.path.exists(current_local_path):
                print(f"[Warn] File not found locally: {current_local_path}")
        fixed_refs.append(r)
        
    return fixed_refs


@app.post("/grade-matrix", summary="Chấm ma trận N bài SV × M ảnh chuẩn (Best-Match)")
async def grade_matrix(
    student_files: list[UploadFile] = File(..., description="Nhiều ảnh bài thi của SV"),
    class_id: str = Form(..., description="ID của lớp đã có nhiều ảnh chuẩn"),
    authorization: Optional[str] = Header(None)
):
    """
    Cơ chế chấm:
      - Lấy danh sách M ảnh chuẩn của lớp.
      - Với mỗi bài SV, so sánh lần lượt với TẤT CẢ M ảnh chuẩn → tạo bảng comparisons.
      - Chọn ảnh chuẩn cho điểm cao nhất làm best_match → tính điểm tổng.
      - Trả về cảnh báo nếu SV trùng câu (matched cùng ref_index) hoặc thiếu câu.
    """
    if not class_id:
        raise HTTPException(status_code=400, detail="Cần chọn lớp học")

    cls = firebase_service.get_class(class_id)
    if not cls:
        raise HTTPException(status_code=404, detail="Lớp không tồn tại")

    refs = _collect_class_references(cls)
    if not refs:
        raise HTTPException(status_code=400, detail="Lớp chưa có ảnh chuẩn nào")

    class_name = cls.get('name', '')
    user = get_current_user(authorization) if authorization else None
    mssv = user['mssv'] if user else 'unknown'
    processor = get_processor()

    items = []  # mỗi phần tử = 1 ảnh SV với toàn bộ comparisons
    for idx, sf in enumerate(student_files):
        try:
            ts = datetime.now().strftime('%Y%m%d%H%M%S')
            student_filename = f"student_{ts}_{idx}_{sf.filename}"
            student_path = os.path.join(UPLOAD_DIR, student_filename)
            with open(student_path, "wb") as buffer:
                shutil.copyfileobj(sf.file, buffer)

            student_url = f"{BASE_URL}/uploads/{student_filename}"

            # So với từng ảnh chuẩn
            comparisons = []
            best_idx = -1
            best_score = -1
            print(f"[Matrix] Grading file {idx+1}/{len(student_files)}: {sf.filename}")

            for r_idx, ref in enumerate(refs):
                try:
                    ref_start = time.time()
                    cmp_res = processor.compare_and_grade(student_path, ref['path'])
                    ref_time = time.time() - ref_start
                    
                    g = cmp_res.get('grading', {})
                    score = int(g.get('score', 0) or 0)
                    print(f"    - Ref {r_idx} result: score={score}, time={ref_time:.2f}s")
                    
                    comparisons.append({
                        'ref_index': r_idx,
                        'ref_name': ref.get('name', f'Ảnh chuẩn {r_idx+1}'),
                        'ref_url': ref.get('url', ''),
                        'score': score,
                        'breakdown': g.get('breakdown', {}),
                        'breakdown_detail': g.get('breakdown_detail', {}),
                        'feedback': g.get('feedback', ''),
                        'student_detections': cmp_res.get('student_detections', {}),
                        'reference_detections': cmp_res.get('reference_detections', {})
                    })
                    if score > best_score:
                        best_score = score
                        best_idx = r_idx
                except Exception as cmp_err:
                    print(f"    - Ref {r_idx} Error: {cmp_err}")
                    comparisons.append({
                        'ref_index': r_idx,
                        'ref_name': ref.get('name', f'Ảnh chuẩn {r_idx+1}'),
                        'ref_url': ref.get('url', ''),
                        'score': 0,
                        'error': str(cmp_err)
                    })

            best = comparisons[best_idx] if best_idx >= 0 else None

            # Anti-cheating: dựa trên ảnh SV
            anti_cheat = {'is_duplicate': False}
            if firebase_service.enabled and class_name:
                try:
                    existing_fps = firebase_service.get_class_fingerprints(class_name, exclude_student=mssv)
                    anti_cheat = processor.check_duplicate(student_path, existing_fps)
                except Exception as ac_err:
                    print(f"[AntiCheat-Matrix] Error: {ac_err}")

            # Lưu submission (mỗi bài SV = 1 submission, gắn với ref tốt nhất)
            submission_id = None
            if firebase_service.enabled and best:
                ref_obj = refs[best['ref_index']]
                submission_id = firebase_service.save_result(mssv, {
                    'score': best['score'],
                    'similarity': best['score'],
                    'student_image_url': student_url,
                    'reference_image_url': ref_obj.get('url', ''),
                    'student_image_path': student_path,
                    'reference_image_path': ref_obj.get('path', ''),
                    'feedback': best.get('feedback', ''),
                    'breakdown': best.get('breakdown', {}),
                    'breakdown_detail': best.get('breakdown_detail', {}),
                    'student_detections': best.get('student_detections', {}),
                    'reference_detections': best.get('reference_detections', {}),
                    'class_name': class_name,
                    'matched_ref_index': best['ref_index'],
                    'matched_ref_name': best['ref_name'],
                    'all_comparisons': [{'ref_index': c['ref_index'], 'ref_name': c['ref_name'], 'score': c['score']} for c in comparisons],
                })
                if submission_id:
                    firebase_service.save_image_fingerprint(
                        submission_id, mssv, class_name,
                        anti_cheat.get('file_hash', ''),
                        anti_cheat.get('phash', '')
                    )
                    if anti_cheat.get('is_duplicate'):
                        firebase_service.save_cheating_flag(submission_id, {
                            'type': anti_cheat['duplicate_type'],
                            'matches': anti_cheat.get('matched_submissions', []),
                            'detected_at': datetime.now().isoformat()
                        })

            items.append({
                'status': 'ok',
                'filename': sf.filename,
                'student_image_url': student_url,
                'comparisons': comparisons,
                'best_match': best,
                'anti_cheating': {
                    'is_duplicate': anti_cheat.get('is_duplicate', False),
                    'duplicate_type': anti_cheat.get('duplicate_type'),
                    'matched_submissions': anti_cheat.get('matched_submissions', []),
                },
                'submission_id': submission_id
            })
        except Exception as e:
            items.append({'status': 'error', 'filename': sf.filename, 'error': str(e)})

    # Tổng hợp & cảnh báo
    matched_indices = [it['best_match']['ref_index'] for it in items if it.get('best_match')]
    warnings = []
    for r_idx, ref in enumerate(refs):
        cnt = matched_indices.count(r_idx)
        if cnt == 0:
            warnings.append(f"⚠️ Không có bài làm khớp với '{ref.get('name', f'Ảnh chuẩn {r_idx+1}')}'")
        elif cnt > 1:
            warnings.append(f"⚠️ Có {cnt} bài cùng khớp với '{ref.get('name', f'Ảnh chuẩn {r_idx+1}')}' — có thể trùng câu")

    ok_items = [it for it in items if it['status'] == 'ok' and it.get('best_match')]
    avg_score = round(sum(it['best_match']['score'] for it in ok_items) / max(1, len(ok_items)), 1) if ok_items else 0

    return {
        'class_id': class_id,
        'class_name': class_name,
        'total_students': len(student_files),
        'total_references': len(refs),
        'references': [{'index': i, 'name': r.get('name'), 'url': r.get('url')} for i, r in enumerate(refs)],
        'avg_score': avg_score,
        'warnings': warnings,
        'items': items
    }


# ═══════════════════════════════════════════════════════════════════════════════
# STUDENT: Lịch sử & Profile
# ═══════════════════════════════════════════════════════════════════════════════

@app.get("/student/submissions", summary="Lịch sử chấm điểm của SV")
async def get_student_submissions(class_name: Optional[str] = None, authorization: Optional[str] = Header(None)):
    user = require_auth(authorization)
    return firebase_service.get_student_submissions(user['mssv'], class_name)


@app.get("/student/submissions/{submission_id}", summary="Chi tiết 1 bài nộp của SV")
async def get_student_submission_detail(submission_id: str, authorization: Optional[str] = Header(None)):
    user = require_auth(authorization)
    sub = firebase_service.get_submission(submission_id)
    if not sub or sub.get('student_id') != user['mssv']:
        raise HTTPException(status_code=404, detail="Không tìm thấy bài nộp")
    return sub


@app.delete("/student/submissions/{submission_id}", summary="SV xóa 1 bài nộp của mình")
async def delete_student_submission(submission_id: str, authorization: Optional[str] = Header(None)):
    user = require_auth(authorization)
    sub = firebase_service.get_submission(submission_id)
    if not sub or sub.get('student_id') != user['mssv']:
        raise HTTPException(status_code=404, detail="Không tìm thấy bài nộp")
    ok = firebase_service.delete_submission(submission_id)
    if not ok:
        raise HTTPException(status_code=500, detail="Lỗi xóa bài nộp")
    return {"status": "deleted", "id": submission_id}


@app.delete("/student/submissions", summary="SV xóa nhiều bài nộp")
async def delete_student_submissions_bulk(data: dict, authorization: Optional[str] = Header(None)):
    user = require_auth(authorization)
    ids = data.get('ids', [])
    results = []
    for sid in ids:
        sub = firebase_service.get_submission(sid)
        if sub and sub.get('student_id') == user['mssv']:
            ok = firebase_service.delete_submission(sid)
            results.append({'id': sid, 'status': 'deleted' if ok else 'error'})
        else:
            results.append({'id': sid, 'status': 'not_found'})
    return {'results': results}


# ═══════════════════════════════════════════════════════════════════════════════
# ADMIN: Submissions, Regrade, Export
# ═══════════════════════════════════════════════════════════════════════════════

@app.get("/admin/submissions", summary="Lấy tất cả bài nộp")
async def get_submissions(class_name: Optional[str] = None, authorization: Optional[str] = Header(None)):
    require_admin(authorization)
    try:
        return firebase_service.get_all_submissions(class_name)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/admin/regrade", summary="Chấm lại hàng loạt")
async def regrade_submissions(data: dict, authorization: Optional[str] = Header(None)):
    require_admin(authorization)
    ids = data.get('ids', [])
    new_ref_path = data.get('reference_image_path', None)
    results = []
    processor = get_processor()

    for sid in ids:
        try:
            sub = firebase_service.get_submission(sid)
            if not sub:
                results.append({'id': sid, 'status': 'not_found'})
                continue
            student_path = sub.get('student_image_path')
            if not student_path:
                results.append({'id': sid, 'status': 'missing_paths'})
                continue

            # Nếu admin chỉ định ảnh chuẩn mới → dùng nó
            if new_ref_path:
                result = processor.compare_and_grade(student_path, new_ref_path)
                best_score = result['grading']['score']
                update_data = {
                    'score': best_score,
                    'similarity': result['grading']['similarity'],
                    'feedback': result['grading']['feedback'],
                    'breakdown': result['grading'].get('breakdown', {}),
                    'breakdown_detail': result['grading'].get('breakdown_detail', {}),
                    'student_detections': result.get('student_detections', {}),
                    'reference_detections': result.get('reference_detections', {}),
                    'reference_image_path': new_ref_path
                }
            else:
                # Best-match: tìm lớp → lấy tất cả ảnh chuẩn → chọn best
                refs = []
                class_name = sub.get('class_name', '')
                if class_name:
                    all_classes = firebase_service.get_all_classes() or []
                    for c in all_classes:
                        if c.get('name') == class_name:
                            refs = _collect_class_references(c)
                            break

                if not refs:
                    # Fallback: dùng ảnh chuẩn đã lưu trong submission
                    ref_path = sub.get('reference_image_path')
                    if not ref_path:
                        results.append({'id': sid, 'status': 'missing_paths'})
                        continue
                    refs = [{'name': os.path.basename(ref_path), 'path': ref_path}]

                best_result = None
                best_score = -1
                best_ref = None
                all_comparisons = []
                for r_idx, ref in enumerate(refs):
                    try:
                        cmp_res = processor.compare_and_grade(student_path, ref['path'])
                        score = int(cmp_res.get('grading', {}).get('score', 0) or 0)
                        all_comparisons.append({
                            'ref_index': r_idx,
                            'ref_name': ref.get('name', f'Ảnh chuẩn {r_idx+1}'),
                            'score': score
                        })
                        if score > best_score:
                            best_score = score
                            best_result = cmp_res
                            best_ref = ref
                    except Exception:
                        pass

                if best_result is None:
                    results.append({'id': sid, 'status': 'error', 'detail': 'Không thể so sánh'})
                    continue

                update_data = {
                    'score': best_result['grading']['score'],
                    'similarity': best_result['grading']['similarity'],
                    'feedback': best_result['grading']['feedback'],
                    'breakdown': best_result['grading'].get('breakdown', {}),
                    'breakdown_detail': best_result['grading'].get('breakdown_detail', {}),
                    'student_detections': best_result.get('student_detections', {}),
                    'reference_detections': best_result.get('reference_detections', {}),
                    'reference_image_path': best_ref.get('path', ''),
                    'reference_image_url': best_ref.get('url', ''),
                    'matched_ref_name': best_ref.get('name', ''),
                }
                if len(refs) > 1:
                    update_data['all_comparisons'] = all_comparisons

            firebase_service.update_result(sid, update_data)
            results.append({'id': sid, 'status': 'ok', 'score': best_score})
        except Exception as e:
            results.append({'id': sid, 'status': 'error', 'detail': str(e)})
    return {'results': results}


@app.delete("/admin/submissions/{submission_id}", summary="Xóa 1 bài nộp")
async def delete_submission(submission_id: str, authorization: Optional[str] = Header(None)):
    require_admin(authorization)
    ok = firebase_service.delete_submission(submission_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Không tìm thấy bài nộp")
    return {"status": "deleted", "id": submission_id}


@app.delete("/admin/submissions", summary="Xóa nhiều bài nộp")
async def delete_submissions_bulk(data: dict, authorization: Optional[str] = Header(None)):
    require_admin(authorization)
    ids = data.get('ids', [])
    results = []
    for sid in ids:
        ok = firebase_service.delete_submission(sid)
        results.append({'id': sid, 'status': 'deleted' if ok else 'error'})
    return {'results': results}


@app.get("/admin/export-csv", summary="Xuất bảng điểm CSV")
async def export_csv(authorization: Optional[str] = Header(None)):
    require_admin(authorization)
    import io, csv
    from fastapi.responses import StreamingResponse
    submissions = firebase_service.get_all_submissions()
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(['MSSV', 'Lớp', 'Thời gian', 'Điểm', 'SSIM (40)', 'Pixel (30)', 'Màu (30)', 'Gian lận', 'Nhận xét'])
    for s in submissions:
        bd = s.get('breakdown', {})
        cheat = '⚠️ CÓ' if s.get('cheating_flag') else ''
        writer.writerow([
            s.get('student_id', ''),
            s.get('class_name', ''),
            s.get('timestamp', ''),
            s.get('score', ''),
            bd.get('structure', ''),
            bd.get('pixel_match', ''),
            bd.get('color_distribution', ''),
            cheat,
            s.get('feedback', '')
        ])
    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type='text/csv',
        headers={'Content-Disposition': 'attachment; filename="bang_diem_DSP.csv"'}
    )


# ═══════════════════════════════════════════════════════════════════════════════
# ANTI-CHEATING (Admin)
# ═══════════════════════════════════════════════════════════════════════════════

@app.get("/admin/cheating", summary="Lấy danh sách bài nộp bị đánh dấu gian lận")
async def get_cheating_submissions(class_name: Optional[str] = None, authorization: Optional[str] = Header(None)):
    require_admin(authorization)
    return firebase_service.get_cheating_submissions(class_name)


@app.post("/admin/check-duplicates", summary="Quét trùng lặp cho 1 lớp")
async def check_class_duplicates(data: dict, authorization: Optional[str] = Header(None)):
    """Quét tất cả bài nộp trong lớp để tìm ảnh trùng lặp giữa các sinh viên."""
    require_admin(authorization)
    class_name = data.get('class_name', '').strip()
    if not class_name:
        raise HTTPException(status_code=400, detail="Thiếu tên lớp")

    fingerprints = firebase_service.get_class_fingerprints(class_name)
    if len(fingerprints) < 2:
        return {'duplicates': [], 'total_checked': len(fingerprints), 'message': 'Không đủ bài nộp để so sánh'}

    duplicates = []
    checked_pairs = set()

    for i, fp1 in enumerate(fingerprints):
        for j, fp2 in enumerate(fingerprints):
            if i >= j:
                continue
            pair_key = tuple(sorted([fp1.get('submission_id', ''), fp2.get('submission_id', '')]))
            if pair_key in checked_pairs:
                continue
            checked_pairs.add(pair_key)

            # So sánh file hash (exact copy)
            if fp1.get('file_hash') and fp1['file_hash'] == fp2.get('file_hash'):
                duplicates.append({
                    'type': 'exact',
                    'student_1': fp1.get('student_id'),
                    'student_2': fp2.get('student_id'),
                    'submission_1': fp1.get('submission_id'),
                    'submission_2': fp2.get('submission_id'),
                    'similarity': 100.0
                })
                continue

            # So sánh perceptual hash
            if fp1.get('phash') and fp2.get('phash'):
                from processor import DSPProcessor
                distance = DSPProcessor.hamming_distance(fp1['phash'], fp2['phash'])
                total_bits = len(fp1['phash']) * 4
                similarity = round((1 - distance / total_bits) * 100, 1)
                if distance <= 10:
                    duplicates.append({
                        'type': 'similar',
                        'student_1': fp1.get('student_id'),
                        'student_2': fp2.get('student_id'),
                        'submission_1': fp1.get('submission_id'),
                        'submission_2': fp2.get('submission_id'),
                        'similarity': similarity,
                        'hamming_distance': distance
                    })

    return {
        'duplicates': duplicates,
        'total_checked': len(fingerprints),
        'total_pairs': len(checked_pairs),
        'total_duplicates': len(duplicates)
    }


# ═══════════════════════════════════════════════════════════════════════════════
# FILES & REPORTS
# ═══════════════════════════════════════════════════════════════════════════════

@app.get("/uploads/{filename}")
async def get_upload(filename: str):
    file_path = os.path.join(UPLOAD_DIR, filename)
    if os.path.exists(file_path):
        return FileResponse(file_path)
    raise HTTPException(status_code=404, detail="Không tìm thấy ảnh")


@app.get("/report/{filename}")
async def get_report(filename: str):
    file_path = os.path.join(REPORTS_DIR, filename)
    if os.path.exists(file_path):
        return FileResponse(file_path, media_type='application/pdf', filename=filename)
    raise HTTPException(status_code=404, detail="Không tìm thấy báo cáo")


@app.post("/generate-report")
async def create_report(data: dict):
    try:
        report_name = f"report_{data.get('id', 'demo')}.pdf"
        report_path = os.path.join(REPORTS_DIR, report_name)
        generate_pdf_report(data, report_path)
        return {"report_url": f"{BASE_URL}/report/{report_name}"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ═══════════════════════════════════════════════════════════════════════════════
# SERVE PAGES
# ═══════════════════════════════════════════════════════════════════════════════

app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")


@app.get("/", response_class=HTMLResponse)
async def serve_index():
    with open(os.path.join(FRONTEND_DIR, "login.html"), "r", encoding="utf-8") as f:
        return HTMLResponse(content=f.read())


@app.get("/login", response_class=HTMLResponse)
async def serve_login():
    with open(os.path.join(FRONTEND_DIR, "login.html"), "r", encoding="utf-8") as f:
        return HTMLResponse(content=f.read())


@app.get("/dashboard", response_class=HTMLResponse)
async def serve_dashboard():
    with open(os.path.join(FRONTEND_DIR, "index.html"), "r", encoding="utf-8") as f:
        return HTMLResponse(content=f.read())


@app.get("/admin", response_class=HTMLResponse)
async def serve_admin():
    with open(os.path.join(FRONTEND_DIR, "admin.html"), "r", encoding="utf-8") as f:
        return HTMLResponse(content=f.read())


@app.get("/admin-login", response_class=HTMLResponse)
async def serve_admin_login():
    with open(os.path.join(FRONTEND_DIR, "admin_login.html"), "r", encoding="utf-8") as f:
        return HTMLResponse(content=f.read())


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    uvicorn.run(app, host="0.0.0.0", port=port)
