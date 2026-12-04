import datetime
import json
import random 
import razorpay

from decimal import Decimal
from django.shortcuts import render, redirect, get_object_or_404
from django.http import Http404
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.core.mail import send_mail
from django.utils import timezone
from functools import wraps
from django.db.models import Q, Count, Sum, Value, DecimalField, FloatField, IntegerField, Max, Avg, OuterRef, Subquery
from django.db import models, IntegrityError
from django.db.models.functions import Coalesce
from django.core.paginator import Paginator
from django.contrib import messages
from django.conf import settings
from django.views.decorators.csrf import csrf_exempt
from django.urls import reverse
from .models import Quiz

from .forms import RegistrationForm, CourseForm, CourseContentForm, StudentProfileForm, StudentPasswordChangeForm, InstructorProfileForm, ContactInstructorForm, InstructorReplyForm, QuizForm, QuestionForm, FeedbackForm, AdminNotificationForm
from .models import Cart, Course, CourseContent, PasswordResetOTP, Student, UserProfile, Payment, Enrollment, Instructor, InstructorMessage, Quiz, Question, QuizAttempt, Feedback, Notification
from .email_utils import (
    send_payment_confirmation_email,
    send_enrollment_confirmation_email,
    send_course_completion_email,
)

def get_user_role(user):
   
    if not user or not user.is_authenticated:
        return None
    if user.is_superuser or user.is_staff:
        return "admin"
    profile = UserProfile.objects.filter(user=user).first()
    if profile:
        return profile.role
    if Instructor.objects.filter(email=user.email).exists():
        return "instructor"
    return "student"

def is_admin_user(user):
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser or user.is_staff:
        return True
    profile = UserProfile.objects.filter(user=user).first()
    return bool(profile and profile.role == "admin")

def ensure_user_profile(user):
   
    if not user or not user.is_authenticated:
        return None
    role = get_user_role(user)
    profile = UserProfile.objects.filter(user=user).first()
    if profile:
        if (user.is_superuser or user.is_staff) and profile.role != "admin":
            profile.role = "admin"
            profile.save(update_fields=["role"])
        return profile
    profile, _ = UserProfile.objects.get_or_create(
        user=user,
        defaults={"role": role}
    )
    return profile

def admin_required(view_func):
   
    @wraps(view_func)
    def _wrapped_view(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect(f"{reverse('login')}?next={request.path}")
        if not is_admin_user(request.user):
            messages.error(request, "Access restricted: Administrator privileges are required to view that page.")
            return redirect("dashboard")
        return view_func(request, *args, **kwargs)
    return _wrapped_view

razorpay_client = razorpay.Client(
    auth=(
        settings.RAZORPAY_KEY_ID,
        settings.RAZORPAY_KEY_SECRET
    )
)

def get_enrolled_course_ids_for_user(user):
    """Return active/completed course IDs for the authenticated user's student profile."""
    if not user or not user.is_authenticated or not user.email:
        return set()
    student = Student.objects.filter(email__iexact=user.email).first()
    if not student:
        return set()
    return set(
        Enrollment.objects.filter(
            student=student,
            status__in=["active", "completed"],
        ).values_list("course_id", flat=True)
    )


def create_user_notification(target_user_or_student, title, message, link=""):
    """Create an in-app Notification for a User or Student (resolved by email)."""
    target_user = None
    if isinstance(target_user_or_student, User):
        target_user = target_user_or_student
    elif isinstance(target_user_or_student, Student) and target_user_or_student.email:
        target_user = User.objects.filter(email__iexact=target_user_or_student.email).first()
    if not target_user:
        return None
    return Notification.objects.create(
        user=target_user,
        title=title[:200],
        message=message,
        link=link[:255],
    )


def _get_dashboard_notifications(user, limit=6):
    """Return recent user/broadcast notifications and unread count for dashboards."""
    notifications_qs = Notification.objects.filter(
        Q(user=user) | Q(user__isnull=True)
    ).order_by("-timestamp", "-notification_id")
    return list(notifications_qs[:limit]), notifications_qs.filter(is_read=False).count()


def get_platform_stats_context():
    """Return shared live platform metrics for homepage and About Us pages."""
    return {
        "total_courses": Course.objects.filter(is_active=True).count(),
        "total_students": Student.objects.count(),
        "total_instructors": Instructor.objects.count(),
        "total_quizzes": CourseContent.objects.filter(content_type="quiz").count(),
        "total_enrolled_students": Enrollment.objects.filter(status__in=["active", "completed"]).values("student").distinct().count(),
        "total_enrollments": Enrollment.objects.filter(status__in=["active", "completed"]).count(),
    }


def home_view(request):
    enrollment_count_sq = (
        Enrollment.objects.filter(course=OuterRef("pk"), status__in=["active", "completed"])
        .values("course")
        .annotate(cnt=Count("pk"))
        .values("cnt")[:1]
    )
    avg_rating_sq = (
        Feedback.objects.filter(course=OuterRef("pk"))
        .values("course")
        .annotate(avg=Avg("rating"))
        .values("avg")[:1]
    )
    feedback_count_sq = (
        Feedback.objects.filter(course=OuterRef("pk"))
        .values("course")
        .annotate(cnt=Count("pk"))
        .values("cnt")[:1]
    )
    lessons_count_sq = (
        CourseContent.objects.filter(course=OuterRef("pk"))
        .values("course")
        .annotate(cnt=Count("pk"))
        .values("cnt")[:1]
    )

    courses = (
        Course.objects.filter(is_active=True)
        .select_related("instructor")
        .annotate(
            top_enrolled_count=Coalesce(Subquery(enrollment_count_sq, output_field=IntegerField()), Value(0)),
            top_avg_rating=Coalesce(Subquery(avg_rating_sq, output_field=FloatField()), Value(0.0)),
            top_feedback_count=Coalesce(Subquery(feedback_count_sq, output_field=IntegerField()), Value(0)),
            top_lessons_count=Coalesce(Subquery(lessons_count_sq, output_field=IntegerField()), Value(0)),
        )
        .order_by("-top_enrolled_count", "-top_avg_rating", "-created_at")[:6]
    )
    categories = Course.CATEGORY_CHOICES
    testimonials = (
        Feedback.objects.filter(course__is_active=True)
        .exclude(comment__isnull=True)
        .exclude(comment__exact="")
        .select_related("student", "course")
        .order_by("-rating", "-created_at")[:3]
    )

    context = {
        "courses": courses,
        "categories": categories,
        "testimonials": testimonials,
        "enrolled_course_ids": get_enrolled_course_ids_for_user(request.user),
        **get_platform_stats_context(),
    }
    return render(request, "home.html", context)

def register_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard")

    if request.method == "POST":
        form = RegistrationForm(request.POST)

        if form.is_valid():
            user = form.save()
            messages.success(request, f"Account created successfully for {user.username}! Please log in to get started.")
            return redirect("login")
        else:
            messages.error(request, "Registration failed. Please correct the highlighted errors below.")

    else:
        form = RegistrationForm()

    return render(request, "register.html", {"form": form})

def login_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard")

    if request.method == "POST":
        username_input = request.POST.get("username", "").strip()
        password = request.POST.get("password", "")

        user = authenticate(
            request,
            username=username_input,
            password=password
        )

        if user is None and "@" in username_input:
            user_by_email = User.objects.filter(email__iexact=username_input).first()
            if user_by_email:
                user = authenticate(
                    request,
                    username=user_by_email.username,
                    password=password
                )

        if user is not None:
            login(request, user)
            profile = ensure_user_profile(user)
            role = get_user_role(user)
            role_display = f" ({role.title()})" if role else ""
            messages.success(request, f"Welcome back, {user.first_name or user.username}! You are now signed in{role_display}.")

            next_url = request.POST.get("next") or request.GET.get("next")
            if next_url and next_url.startswith("/"):
                return redirect(next_url)
            if is_admin_user(user):
                return redirect("admin_dashboard")
            if role == "instructor":
                return redirect("instructor_courses")
            return redirect("dashboard")

        candidate = User.objects.filter(username__iexact=username_input).first()
        if not candidate and "@" in username_input:
            candidate = User.objects.filter(email__iexact=username_input).first()

        if candidate and candidate.check_password(password) and not candidate.is_active:
            error_msg = "Your account has been deactivated. Please contact an administrator for assistance."
            messages.error(request, error_msg)
            return render(request, "login.html", {"error": error_msg})

        messages.error(request, "Invalid username or password. Please try again.")
        return render(
            request,
            "login.html",
            {"error": "Invalid username or password."}
        )

    return render(request, "login.html")

@login_required
def dashboard_view(request):
    profile = ensure_user_profile(request.user)
    user_role = get_user_role(request.user)
    is_admin = is_admin_user(request.user)

    student = get_student_for_user(request.user)

    if student:
        enrollments = (
            Enrollment.objects.filter(
                student=student,
                status__in=["active", "completed"]
            )
            .select_related("course", "course__instructor")
            .order_by("-enrollment_date")
        )
        feedbacks = Feedback.objects.filter(student=student)
        feedback_map = {f.course_id: f for f in feedbacks}

        course_ids = [e.course_id for e in enrollments]
        active_quizzes_by_course = dict(
            Quiz.objects.filter(course_id__in=course_ids, is_active=True)
            .values("course_id")
            .annotate(cnt=Count("quiz_id"))
            .values_list("course_id", "cnt")
        )
        lessons_by_course = dict(
            CourseContent.objects.filter(course_id__in=course_ids)
            .values("course_id")
            .annotate(cnt=Count("content_id"))
            .values_list("course_id", "cnt")
        )
        attempted_by_course = {}
        passed_by_course = {}
        for row in (
            QuizAttempt.objects.filter(student=student, quiz__course_id__in=course_ids)
            .values("quiz__course_id")
            .annotate(
                attempted=Count("quiz_id", distinct=True),
                passed=Count("quiz_id", filter=Q(passed=True), distinct=True),
            )
        ):
            attempted_by_course[row["quiz__course_id"]] = row["attempted"]
            passed_by_course[row["quiz__course_id"]] = row["passed"]

        for e in enrollments:
            e.feedback = feedback_map.get(e.course_id)
            total_q = active_quizzes_by_course.get(e.course_id, 0)
            total_l = lessons_by_course.get(e.course_id, 0)
            attempted_q = attempted_by_course.get(e.course_id, 0)
            passed_q = passed_by_course.get(e.course_id, 0)

            if e.status == "completed":
                e.progress_percent = 100
                e.learning_state = "completed"
                e.certificate_available = True
            elif total_q > 0:
                if attempted_q == 0:
                    e.progress_percent = 0
                    e.learning_state = "not_started"
                elif passed_q > 0:
                    e.progress_percent = min(95, max(25, int(round((passed_q / total_q) * 90))))
                    e.learning_state = "active"
                else:
                    e.progress_percent = max(15, int(round((attempted_q / total_q) * 40)))
                    e.learning_state = "active"
                e.certificate_available = False
            else:
                if total_l > 0 or e.feedback is not None:
                    e.progress_percent = 50 if e.feedback is not None else 25
                    e.learning_state = "active"
                else:
                    e.progress_percent = 0
                    e.learning_state = "not_started"
                e.certificate_available = False
    else:
        enrollments = Enrollment.objects.none()

    total_enrolled = enrollments.count()

    instructor = None
    authored_courses = Course.objects.none()
    if user_role == "instructor":
        instructor = get_instructor_for_user(request.user)
        if instructor:
            authored_courses = (
                Course.objects.filter(instructor=instructor)
                .annotate(
                    active_enrollments=Count(
                        "enrollments",
                        filter=Q(enrollments__status__in=["active", "completed"])
                    )
                )
                .order_by("-created_at")
            )

    sent_messages = (
        InstructorMessage.objects.filter(
            Q(sender_user=request.user) | Q(sender_email__iexact=request.user.email)
        )
        .select_related("instructor", "course")
        .order_by("-created_at")
    )
    sent_messages_count = sent_messages.count()
    replied_messages_count = sent_messages.exclude(reply_text="").count()

    completed_courses_count = enrollments.filter(status="completed").count()
    enrolled_course_ids = enrollments.values_list("course_id", flat=True)
    total_student_quizzes = max(
        Quiz.objects.filter(course_id__in=enrolled_course_ids, is_active=True).count(),
        CourseContent.objects.filter(course_id__in=enrolled_course_ids, content_type="quiz").count()
    )

    student_recent_quiz_attempts = (
        QuizAttempt.objects.filter(student=student)
        .select_related("quiz", "quiz__course")
        .order_by("-completed_at")[:5]
    ) if student else QuizAttempt.objects.none()

    authored_course_ids = authored_courses.values_list("course_id", flat=True)
    instructor_quizzes_count = CourseContent.objects.filter(course_id__in=authored_course_ids, content_type="quiz").count()
    instructor_students_count = Enrollment.objects.filter(course_id__in=authored_course_ids, status__in=["active", "completed"]).values("student").distinct().count()

    active_enrollments_count = enrollments.filter(status="active").count()
    student_chart_status_labels = ["In Progress", "Completed"]
    student_chart_status_data = [active_enrollments_count, completed_courses_count]

    student_cats_map = dict(Course.CATEGORY_CHOICES)
    student_cat_counts = (
        enrollments.values("course__category")
        .annotate(count=Count("course_id"))
        .order_by("-count")
    )
    student_chart_cat_labels = [student_cats_map.get(sc["course__category"], sc["course__category"].replace("_", " ").title()) for sc in student_cat_counts]
    student_chart_cat_data = [sc["count"] for sc in student_cat_counts]

    instructor_recent_messages = (
        InstructorMessage.objects.filter(instructor=instructor)
        .select_related("course", "sender_user")
        .order_by("-created_at")[:6]
    ) if (user_role == "instructor" and instructor) else InstructorMessage.objects.none()

    instructor_recent_activity = (
        Enrollment.objects.filter(course__instructor=instructor)
        .select_related("student", "course")
        .order_by("-enrollment_date")[:6]
    ) if (user_role == "instructor" and instructor) else Enrollment.objects.none()

    instructor_unread_messages_count = (
        InstructorMessage.objects.filter(instructor=instructor, is_read=False).count()
    ) if (user_role == "instructor" and instructor) else 0

    student_recent_activity = (
        Enrollment.objects.filter(student=student)
        .select_related("course", "course__instructor")
        .order_by("-enrollment_date")[:6]
    ) if student else Enrollment.objects.none()

    active_tab = request.GET.get("tab", "courses").strip().lower()
    if active_tab not in ["courses", "messages"]:
        active_tab = "courses"

    dashboard_notifications, dashboard_unread_notifications_count = _get_dashboard_notifications(
        request.user, limit=6
    )

    return render(
        request,
        "dashboard.html",
        {
            "profile": profile,
            "user_role": user_role,
            "is_admin": is_admin,
            "student": student,
            "enrollments": enrollments,
            "total_enrolled": total_enrolled,
            "active_enrollments_count": active_enrollments_count,
            "completed_courses_count": completed_courses_count,
            "total_student_quizzes": total_student_quizzes,
            "instructor": instructor,
            "authored_courses": authored_courses,
            "total_authored": authored_courses.count(),
            "instructor_quizzes_count": instructor_quizzes_count,
            "instructor_students_count": instructor_students_count,
            "sent_messages": sent_messages,
            "sent_messages_count": sent_messages_count,
            "replied_messages_count": replied_messages_count,
            "active_tab": active_tab,
            "student_recent_quiz_attempts": student_recent_quiz_attempts,
            "chart_student_status_labels": json.dumps(student_chart_status_labels),
            "chart_student_status_data": json.dumps(student_chart_status_data),
            "chart_student_cat_labels": json.dumps(student_chart_cat_labels),
            "chart_student_cat_data": json.dumps(student_chart_cat_data),
            "instructor_recent_messages": instructor_recent_messages,
            "instructor_recent_activity": instructor_recent_activity,
            "instructor_unread_messages_count": instructor_unread_messages_count,
            "student_recent_activity": student_recent_activity,
            "dashboard_notifications": dashboard_notifications,
            "dashboard_unread_notifications_count": dashboard_unread_notifications_count,
        }
    )

@login_required
def student_profile_view(request):
  
    student = get_student_for_user(request.user)
    if not student:
        messages.error(request, "Student profile could not be found for your account.")
        return redirect("dashboard")

    enrollments = (
        Enrollment.objects.filter(student=student)
        .select_related("course", "course__instructor")
        .order_by("-enrollment_date")
    )
    payments = (
        Payment.objects.filter(student=student)
        .order_by("-created_at")[:10]
    )

    active_enrollments = enrollments.filter(status="active")
    completed_enrollments = enrollments.filter(status="completed")

    quiz_attempts = (
        QuizAttempt.objects.filter(student=student)
        .select_related("quiz", "quiz__course")
        .order_by("-completed_at")
    )
    total_quiz_attempts = quiz_attempts.count()
    passed_quiz_attempts = quiz_attempts.filter(passed=True).count()
    failed_quiz_attempts = total_quiz_attempts - passed_quiz_attempts
    avg_score = Decimal("0.00")
    if total_quiz_attempts > 0:
        avg_val = quiz_attempts.aggregate(Avg("percentage"))["percentage__avg"]
        if avg_val is not None:
            avg_score = round(Decimal(str(avg_val)), 1)

    student_feedbacks = (
        Feedback.objects.filter(student=student)
        .select_related("course", "course__instructor")
        .order_by("-created_at")
    )

    context = {
        "student": student,
        "enrollments": enrollments,
        "active_enrollments": active_enrollments,
        "completed_enrollments": completed_enrollments,
        "payments": payments,
        "quiz_attempts": quiz_attempts,
        "student_feedbacks": student_feedbacks,
        "total_quiz_attempts": total_quiz_attempts,
        "passed_quiz_attempts": passed_quiz_attempts,
        "failed_quiz_attempts": failed_quiz_attempts,
        "average_quiz_score": avg_score,
        "total_enrolled": enrollments.count(),
        "active_count": active_enrollments.count(),
        "completed_count": completed_enrollments.count(),
        "total_paid": student.paid_total,
        "is_own_profile": True,
        "is_admin": is_admin_user(request.user),
    }
    return render(request, "student_profile.html", context)

@login_required
def student_profile_edit_view(request):
   
    student = get_student_for_user(request.user)
    if not student:
        messages.error(request, "Student profile not found.")
        return redirect("dashboard")

    if request.method == "POST" and request.POST.get("form_action") == "change_password":
        form = StudentProfileForm(instance=student, user=request.user)
        password_form = StudentPasswordChangeForm(request.POST, user=request.user)
        if password_form.is_valid():
            password_form.save()
            update_session_auth_hash(request, request.user)
            messages.success(request, "Your password has been updated successfully!")
            return redirect("student_profile_edit")
        else:
            messages.error(request, "Please correct the password errors below and try again.")
    elif request.method == "POST":
        form = StudentProfileForm(request.POST, request.FILES, instance=student, user=request.user)
        password_form = StudentPasswordChangeForm(user=request.user)
        if form.is_valid():
            form.save()
            messages.success(request, "Your student profile has been updated successfully!")
            return redirect("student_profile")
        else:
            messages.error(request, "Please review the highlighted errors below and try again.")
    else:
        form = StudentProfileForm(instance=student, user=request.user)
        password_form = StudentPasswordChangeForm(user=request.user)

    return render(
        request,
        "student_profile_edit.html",
        {
            "form": form,
            "password_form": password_form,
            "student": student,
        }
    )

@login_required
def user_profile_dispatcher_view(request):
    role = get_user_role(request.user)
    if role == "instructor":
        return redirect("instructor_profile")
    return redirect("student_profile")

@login_required
def instructor_profile_view(request):
    instructor = get_instructor_for_user(request.user)
    if not instructor:
        messages.error(request, "Instructor profile could not be found for your account.")
        return redirect("dashboard")

    authored_courses = Course.objects.filter(instructor=instructor).annotate(
        active_enrollments=Count("enrollments", filter=Q(enrollments__status__in=["active", "completed"]))
    ).order_by("-created_at")

    total_inquiries = InstructorMessage.objects.filter(instructor=instructor).count()
    replied_inquiries = InstructorMessage.objects.filter(instructor=instructor).exclude(reply_text="").count()
    total_quizzes = CourseContent.objects.filter(course__instructor=instructor, content_type="quiz").count()
    enrolled_students = Enrollment.objects.filter(course__instructor=instructor, status__in=["active", "completed"]).values("student_id").distinct().count()

    context = {
        "instructor": instructor,
        "authored_courses": authored_courses,
        "total_authored": authored_courses.count(),
        "total_courses": authored_courses.count(),
        "total_students": instructor.students_count,
        "enrolled_students": enrolled_students,
        "total_quizzes": total_quizzes,
        "total_inquiries": total_inquiries,
        "replied_inquiries": replied_inquiries,
        "is_own_profile": True,
        "is_admin": is_admin_user(request.user),
    }
    return render(request, "instructor_profile.html", context)

@login_required
def instructor_profile_edit_view(request):

    instructor = get_instructor_for_user(request.user)
    if not instructor:
        messages.error(request, "Instructor profile could not be found for your account.")
        return redirect("dashboard")

    if request.method == "POST":
        form = InstructorProfileForm(request.POST, request.FILES, instance=instructor, user=request.user)
        if form.is_valid():
            form.save()
            messages.success(request, "Your instructor profile has been updated successfully!")
            return redirect("instructor_profile")
        else:
            messages.error(request, "Please review the highlighted errors below and try again.")
    else:
        form = InstructorProfileForm(instance=instructor, user=request.user)

    context = {
        "form": form,
        "instructor": instructor,
        "is_own_profile": True,
    }
    return render(request, "instructor_profile_edit.html", context)

@login_required
def student_profile_detail_view(request, student_id):
    target_student = get_object_or_404(Student, student_id=student_id)
    is_admin = is_admin_user(request.user)
    is_owner = bool(request.user.email and target_student.email.lower() == request.user.email.lower())

    if not (is_admin or is_owner):
        messages.error(request, "You are not authorized to view that student profile.")
        return redirect("student_list")

    enrollments = (
        Enrollment.objects.filter(student=target_student)
        .select_related("course", "course__instructor")
        .order_by("-enrollment_date")
    )
    payments = (
        Payment.objects.filter(student=target_student)
        .order_by("-created_at")[:10]
    )
    student_feedbacks = (
        Feedback.objects.filter(student=target_student)
        .select_related("course", "course__instructor")
        .order_by("-created_at")
    )

    active_enrollments = enrollments.filter(status="active")
    completed_enrollments = enrollments.filter(status="completed")

    quiz_attempts = (
        QuizAttempt.objects.filter(student=target_student)
        .select_related("quiz", "quiz__course")
        .order_by("-completed_at")
    )
    total_quiz_attempts = quiz_attempts.count()
    passed_quiz_attempts = quiz_attempts.filter(passed=True).count()
    failed_quiz_attempts = total_quiz_attempts - passed_quiz_attempts
    avg_score = Decimal("0.00")
    if total_quiz_attempts > 0:
        avg_val = quiz_attempts.aggregate(Avg("percentage"))["percentage__avg"]
        if avg_val is not None:
            avg_score = round(Decimal(str(avg_val)), 1)

    context = {
        "student": target_student,
        "enrollments": enrollments,
        "active_enrollments": active_enrollments,
        "completed_enrollments": completed_enrollments,
        "payments": payments,
        "quiz_attempts": quiz_attempts,
        "total_quiz_attempts": total_quiz_attempts,
        "passed_quiz_attempts": passed_quiz_attempts,
        "failed_quiz_attempts": failed_quiz_attempts,
        "average_quiz_score": avg_score,
        "total_enrolled": enrollments.count(),
        "active_count": active_enrollments.count(),
        "completed_count": completed_enrollments.count(),
        "total_paid": target_student.paid_total,
        "is_own_profile": is_owner,
        "is_admin": is_admin,
    }
    return render(request, "student_profile.html", context)

def logout_view(request):
    if request.user.is_authenticated:
        username = request.user.first_name or request.user.username
        logout(request)
        messages.info(request, f"Goodbye {username}! You have been logged out successfully.")
    else:
        logout(request)
        messages.info(request, "You have been logged out.")
    return redirect("login")

def forgot_password_view(request):
    if request.method == "POST":
        email = request.POST.get("email", "").strip()

        try:
            user = User.objects.get(email=email)
        except User.DoesNotExist:
            messages.error(request, "No account was found with this email address.")
            return render(
                request,
                "forgot_password.html",
                {"error": "No account found with this email."}
            )

        otp = str(random.randint(100000, 999999))

        PasswordResetOTP.objects.filter(
            user=user,
            is_verified=False
        ).delete()

        PasswordResetOTP.objects.create(
            user=user,
            otp=otp
        )

        try:
            send_mail(
                subject="EduLearn Password Reset Verification Code",
                message=(
                    f"Hello {user.first_name or user.username},\n\n"
                    f"Your 6-digit verification code is: {otp}\n\n"
                    f"This code will expire in 5 minutes.\n\n"
                    "If you did not request this password reset, please ignore this email.\n\n"
                    "— EduLearn Security Team"
                ),
                from_email=getattr(settings, "DEFAULT_FROM_EMAIL", "noreply@edulearn.local"),
                recipient_list=[email],
                fail_silently=False,
            )
        except Exception as mail_err:
            print(f"[EMAIL ERROR] Failed to send email via {settings.EMAIL_BACKEND}: {mail_err}")
            if settings.EMAIL_BACKEND == 'django.core.mail.backends.smtp.EmailBackend':
                messages.error(request, f"Email delivery failed: {mail_err}. Please check your SMTP settings.")
                return render(request, "forgot_password.html")

        request.session["reset_email"] = email
        messages.success(request, f"A 6-digit verification code has been sent to {email}.")
        return redirect("verify_otp")

    return render(request, "forgot_password.html")

@login_required
def submit_feedback(request, course_id):
    redirect_target = request.POST.get("next") or request.META.get("HTTP_REFERER") or "dashboard"

    if request.method != "POST":
        return redirect(redirect_target)

    student = get_student_for_user(request.user)
    if not student and request.session.get("user_email"):
        student = Student.objects.filter(email__iexact=request.session["user_email"]).first()

    if not student:
        messages.error(request, "You must be logged in as a student to give feedback.")
        return redirect("login")

    course = get_object_or_404(Course, course_id=course_id)
    is_enrolled = Enrollment.objects.filter(
        student=student,
        course=course,
        status__in=["active", "completed"]
    ).exists()

    if not is_enrolled:
        messages.error(request, "You must be enrolled in this course to give feedback.")
        return redirect(redirect_target)

    rating_raw = request.POST.get("rating")
    comment = request.POST.get("comment", "").strip()

    try:
        rating = int(rating_raw)
        if rating < 1 or rating > 5:
            raise ValueError
    except (TypeError, ValueError):
        messages.error(request, "Please select a valid rating between 1 and 5 stars.")
        return redirect(redirect_target)

    try:
        feedback_obj, created = Feedback.objects.update_or_create(
            student=student,
            course=course,
            defaults={
                "rating": rating,
                "comment": comment
            }
        )
    except IntegrityError:
        feedback_obj = Feedback.objects.filter(student=student, course=course).first()
        if feedback_obj:
            feedback_obj.rating = rating
            feedback_obj.comment = comment
            feedback_obj.save(update_fields=["rating", "comment", "updated_at"])
            created = False
        else:
            messages.error(request, "An error occurred while saving your feedback. Please try again.")
            return redirect(redirect_target)

    action_text = "submitted" if created else "updated"
    messages.success(request, f"Your feedback has been {action_text} successfully!")
    return redirect(redirect_target)

def verify_otp_view(request):
    email = request.session.get("reset_email")

    if not email:
        messages.warning(request, "Please request a password reset code first.")
        return redirect("forgot_password")

    dev_otp = None
    if settings.EMAIL_BACKEND == 'django.core.mail.backends.console.EmailBackend':
        user = User.objects.filter(email=email).first()
        if user:
            otp_record = PasswordResetOTP.objects.filter(user=user, is_verified=False).order_by("-created_at").first()
            if otp_record:
                dev_otp = otp_record.otp

    if request.method == "POST":
        entered_otp = request.POST.get("otp", "").strip()

        try:
            user = User.objects.get(email=email)
            otp_record = PasswordResetOTP.objects.filter(
                user=user,
                otp=entered_otp,
                is_verified=False
            ).latest("created_at")

        except (User.DoesNotExist, PasswordResetOTP.DoesNotExist):
            messages.error(request, "Invalid OTP code entered. Please try again.")
            return render(
                request,
                "verify_otp.html",
                {"error": "Invalid OTP.", "dev_otp": dev_otp}
            )

        elapsed_time = timezone.now() - otp_record.created_at

        if elapsed_time.total_seconds() > 300:
            otp_record.delete()
            messages.error(request, "OTP code has expired. Please request a new code.")
            return render(
                request,
                "verify_otp.html",
                {"error": "OTP has expired. Please request a new OTP.", "dev_otp": None}
            )

        otp_record.is_verified = True
        otp_record.save()

        request.session["otp_verified"] = True
        messages.success(request, "OTP code verified successfully! Please choose a new password.")
        return redirect("reset_password")

    return render(request, "verify_otp.html", {"dev_otp": dev_otp})

def reset_password_view(request):
    email = request.session.get("reset_email")
    otp_verified = request.session.get("otp_verified")

    if not email or not otp_verified:
        messages.warning(request, "Session expired or invalid. Please request a password reset.")
        return redirect("forgot_password")

    if request.method == "POST":
        password = request.POST.get("password")
        confirm_password = request.POST.get("confirm_password")

        if password != confirm_password:
            messages.error(request, "Passwords do not match. Please re-enter both fields.")
            return render(
                request,
                "reset_password.html",
                {"error": "Passwords do not match."}
            )

        if len(password) < 8:
            messages.error(request, "Password must be at least 8 characters long.")
            return render(
                request,
                "reset_password.html",
                {"error": "Password must be at least 8 characters."}
            )

        user = User.objects.get(email=email)

        user.set_password(password)
        user.save()

        request.session.pop("reset_email", None)
        request.session.pop("otp_verified", None)

        messages.success(request, "Your password has been reset successfully! You can now log in.")
        return redirect("login")

    return render(request, "reset_password.html")

from django.db.models import Q

def course_list_view(request):

    courses = Course.objects.filter(
        is_active=True
    ).select_related("instructor").annotate(
        enrolled_students_count=Count(
            "enrollments",
            filter=Q(enrollments__status__in=["active", "completed"]),
            distinct=True
        ),
        quizzes_count=Count(
            "contents",
            filter=Q(contents__content_type="quiz"),
            distinct=True
        )
    )

    search_query = request.GET.get("q", "").strip()

    category_filter = request.GET.get(
        "category",
        ""
    ).strip()

    instructor_filter_id = request.GET.get("instructor", "").strip()
    selected_instructor = None
    if instructor_filter_id:
        try:
            parsed_instructor_id = int(instructor_filter_id)
            selected_instructor = Instructor.objects.filter(instructor_id=parsed_instructor_id).first()
            if selected_instructor:
                courses = courses.filter(instructor=selected_instructor)
            else:
                courses = courses.none()
        except (ValueError, TypeError):
            courses = courses.none()

    if search_query:

        normalized_query = search_query.lower().replace(
            " ",
            "_"
        )

        courses = courses.filter(

            Q(title__icontains=search_query) |

            Q(category__icontains=search_query) |

            Q(category__icontains=normalized_query) |

            Q(instructor__first_name__icontains=search_query) |

            Q(instructor__last_name__icontains=search_query)

        )

    if category_filter:

        courses = courses.filter(
            category=category_filter
        )

    courses = courses.order_by(
        "-created_at"
    )

    paginator = Paginator(
        courses,
        6
    )

    page_number = request.GET.get(
        "page"
    )

    page_obj = paginator.get_page(
        page_number
    )

    return render(
        request,
        "course_list.html",
        {
            "courses": page_obj,
            "page_obj": page_obj,
            "search_query": search_query,
            "category_filter": category_filter,
            "instructor_filter_id": instructor_filter_id,
            "selected_instructor": selected_instructor,
            "categories": Course.CATEGORY_CHOICES,
            "enrolled_course_ids": get_enrolled_course_ids_for_user(request.user),
        }
    )

def course_detail_view(request, course_id):
    course = Course.objects.filter(course_id=course_id).first()
    if not course:
        messages.warning(request, "The requested course could not be found.")
        return redirect("course_list")

    is_course_manager = False
    is_enrolled = False
    student = None
    if request.user.is_authenticated:
        if request.user.is_staff or request.user.is_superuser:
            is_course_manager = True
        else:
            profile = UserProfile.objects.filter(user=request.user).first()
            if profile and profile.role == "admin":
                is_course_manager = True
            elif profile and profile.role == "instructor":
                instructor = get_instructor_for_user(request.user)
                if instructor and (course.instructor == instructor or course.instructor is None):
                    is_course_manager = True

        student = get_student_for_user(request.user)
        if student:
            is_enrolled = Enrollment.objects.filter(student=student, course=course, status__in=["active", "completed"]).exists()

    if not course.is_active and not is_course_manager and not is_enrolled:
        messages.warning(request, "This course is currently inactive or unavailable.")
        return redirect("course_list")

    contents = course.contents.all().order_by("order", "content_id")
    course_quizzes = course.quizzes.filter(is_active=True).order_by("created_at")
    quizzes_count = max(course_quizzes.count(), contents.filter(content_type="quiz").count())
    enrolled_students_count = course.enrollments.filter(status__in=["active", "completed"]).count()
    contents_count = contents.count()

    student_quiz_attempts = {}
    if request.user.is_authenticated:
        student = get_student_for_user(request.user)
        if student:
            for att in QuizAttempt.objects.filter(student=student, quiz__course=course).order_by("-completed_at"):
                if att.quiz_id not in student_quiz_attempts:
                    student_quiz_attempts[att.quiz_id] = att

    for qz in course_quizzes:
        qz.user_attempt = student_quiz_attempts.get(qz.quiz_id)

    for item in contents:
        if item.content_type == "quiz" and item.linked_quiz:
            item.user_attempt = student_quiz_attempts.get(item.linked_quiz.quiz_id)

    course_feedbacks = course.feedbacks.select_related("student").order_by("-created_at")

    return render(
        request,
        "course_detail.html",
        {
            "course": course,
            "feedbacks": course_feedbacks,
            "contents": contents,
            "course_quizzes": course_quizzes,
            "is_enrolled": is_enrolled,
            "user_enrollment": Enrollment.objects.filter(student=student, course=course).first() if student else None,
            "is_course_manager": is_course_manager,
            "quizzes_count": quizzes_count,
            "enrolled_students_count": enrolled_students_count,
            "contents_count": contents_count,
            "student_quiz_attempts": student_quiz_attempts,
        }
    )

def instructor_list_view(request):
    q = request.GET.get("q", "").strip()
    specialization_filter = request.GET.get("specialization", "").strip()

    instructors_qs = Instructor.objects.annotate(
        courses_count=Count(
            "course",
            filter=Q(course__is_active=True),
            distinct=True
        ),
        students_count=Count(
            "course__enrollments",
            filter=Q(course__enrollments__status__in=["active", "completed"]),
            distinct=True
        )
    ).order_by("-hire_date")

    if q:
        instructors_qs = instructors_qs.filter(
            Q(first_name__icontains=q) |
            Q(last_name__icontains=q) |
            Q(email__icontains=q) |
            Q(specialization__icontains=q)
        )

    if specialization_filter:
        instructors_qs = instructors_qs.filter(specialization__iexact=specialization_filter)

    specializations = (
        Instructor.objects.exclude(specialization="")
        .values_list("specialization", flat=True)
        .distinct()
        .order_by("specialization")
    )

    paginator = Paginator(instructors_qs, 12)
    page_number = request.GET.get("page")
    page_obj = paginator.get_page(page_number)

    context = {
        "instructors": page_obj,
        "page_obj": page_obj,
        "total_instructors": instructors_qs.count(),
        "search_query": q,
        "specialization_filter": specialization_filter,
        "specializations": specializations,
        "active_tab": "instructors",
    }
    return render(request, "instructor_list.html", context)

def contact_instructor_view(request, instructor_id):
    instructor = get_object_or_404(Instructor, instructor_id=instructor_id)

    course_id = request.GET.get("course_id") or request.POST.get("course_id")
    initial_course = None
    if course_id:
        try:
            initial_course = Course.objects.filter(course_id=course_id, instructor=instructor).first()
        except (ValueError, TypeError):
            initial_course = None

    if request.method == "POST":
        form = ContactInstructorForm(
            request.POST,
            instructor=instructor,
            user=request.user,
            initial_course=initial_course
        )
        if form.is_valid():
            msg = form.save(commit=False)
            msg.instructor = instructor
            if request.user.is_authenticated:
                msg.sender_user = request.user
            msg.save()

            try:
                subject_line = f"[EduLearn] New Inquiry from {msg.sender_name}: {msg.subject}"
                course_label = msg.course.title if msg.course else "General Inquiry"
                body = (
                    f"Hello {instructor.full_name},\n\n"
                    f"You have received a new message on the EduLearn platform:\n\n"
                    f"From: {msg.sender_name} ({msg.sender_email})\n"
                    f"Course: {course_label}\n"
                    f"Subject: {msg.subject}\n\n"
                    f"Message:\n{msg.message}\n\n"
                    f"---\n"
                    f"To reply, send your response directly to {msg.sender_email}.\n"
                )
                send_mail(
                    subject=subject_line,
                    message=body,
                    from_email=getattr(settings, "DEFAULT_FROM_EMAIL", "noreply@edulearn.local"),
                    recipient_list=[instructor.email],
                    fail_silently=True,
                )
            except Exception:
                pass

            messages.success(
                request,
                f"Your message has been delivered to Instructor {instructor.full_name}! They will get back to you at {msg.sender_email}."
            )

            if msg.course:
                return redirect("course_detail", course_id=msg.course.course_id)
            return redirect("instructor_list")
        else:
            messages.error(request, "Please review the highlighted errors below and try again.")
    else:
        form = ContactInstructorForm(
            instructor=instructor,
            user=request.user,
            initial_course=initial_course
        )

    context = {
        "instructor": instructor,
        "form": form,
        "initial_course": initial_course,
    }
    return render(request, "contact_instructor.html", context)

def student_list_view(request):
    q = request.GET.get("q", "").strip()

    students_qs = Student.objects.annotate(
        enrollments_count=Count(
            "enrollments",
            filter=Q(enrollments__status__in=["active", "completed"]),
            distinct=True
        )
    ).order_by("-enrollment_date")

    if q:
        students_qs = students_qs.filter(
            Q(first_name__icontains=q) |
            Q(last_name__icontains=q) |
            Q(email__icontains=q) |
            Q(phone__icontains=q) |
            Q(address__icontains=q)
        )

    paginator = Paginator(students_qs, 12)
    page_number = request.GET.get("page")
    page_obj = paginator.get_page(page_number)

    context = {
        "students": page_obj,
        "page_obj": page_obj,
        "total_students": students_qs.count(),
        "search_query": q,
        "active_tab": "students",
    }
    return render(request, "student_list.html", context)

def directory_view(request):
    q = request.GET.get("q", "").strip()
    active_tab = request.GET.get("tab", "all").strip().lower()
    if active_tab not in ["all", "instructors", "students"]:
        active_tab = "all"

    instructors_qs = Instructor.objects.annotate(
        courses_count=Count(
            "course",
            filter=Q(course__is_active=True),
            distinct=True
        ),
        students_count=Count(
            "course__enrollments",
            filter=Q(course__enrollments__status__in=["active", "completed"]),
            distinct=True
        )
    ).order_by("-hire_date")

    students_qs = Student.objects.annotate(
        enrollments_count=Count(
            "enrollments",
            filter=Q(enrollments__status__in=["active", "completed"]),
            distinct=True
        )
    ).order_by("-enrollment_date")

    if q:
        instructors_qs = instructors_qs.filter(
            Q(first_name__icontains=q) |
            Q(last_name__icontains=q) |
            Q(email__icontains=q) |
            Q(specialization__icontains=q)
        )
        students_qs = students_qs.filter(
            Q(first_name__icontains=q) |
            Q(last_name__icontains=q) |
            Q(email__icontains=q) |
            Q(phone__icontains=q)
        )

    context = {
        "instructors": instructors_qs,
        "students": students_qs,
        "total_instructors": Instructor.objects.count(),
        "total_students": Student.objects.count(),
        "total_courses": Course.objects.filter(is_active=True).count(),
        "search_query": q,
        "active_tab": active_tab,
    }
    return render(request, "directory.html", context)

@login_required
def add_to_cart(request, course_id):
    student = get_student_for_user(request.user)

    if not student:
        messages.error(
            request,
            "No student profile found for this account. Only registered students can enroll in courses."
        )
        return redirect("course_list")

    course = get_object_or_404(
        Course,
        course_id=course_id
    )

    is_already_enrolled = Enrollment.objects.filter(
        student=student,
        course=course,
        status="active"
    ).exists()

    if is_already_enrolled:
        messages.info(
            request,
            f"You are already actively enrolled in '{course.title}'."
        )
        return redirect("course_detail", course_id=course.course_id)

    cart_item, created = Cart.objects.get_or_create(
        student=student,
        course=course
    )

    if created:
        messages.success(
            request,
            f"'{course.title}' was added to your cart."
        )
    else:
        messages.info(
            request,
            f"'{course.title}' is already in your cart."
        )

    return redirect("cart")

@login_required
def remove_from_cart(request, cart_id):
    try:
        student = Student.objects.get(
            email=request.user.email
        )
    except Student.DoesNotExist:
        messages.error(
            request,
            "Student profile not found."
        )
        return redirect("cart")

    cart_item = Cart.objects.filter(
        cart_id=cart_id,
        student=student
    ).first()

    if not cart_item:
        messages.warning(
            request,
            "Item was not found in your cart."
        )
        return redirect("cart")

    course_title = cart_item.course.title
    cart_item.delete()

    messages.success(
        request,
        f"'{course_title}' was removed from your cart."
    )

    return redirect("cart")

    print("NO STUDENT - REDIRECTING TO COURSES")

@login_required
def cart_view(request):

    student = get_student_for_user(request.user)

    if not student:
        messages.error(
            request,
            "No student profile found for this account."
        )
        return redirect("course_list")

    cart_items = Cart.objects.filter(
        student=student
    ).select_related("course")

    return render(
        request,
        "cart.html",
        {
            "cart_items": cart_items,
        }
    )

@login_required
def checkout_view(request):

    student = get_student_for_user(request.user)

    if not student:
        messages.error(
            request,
            "No student profile found for this account."
        )
        return redirect("course_list")

    cart_items = Cart.objects.filter(
        student=student
    ).select_related("course")

    if not cart_items.exists():
        messages.warning(
            request,
            "Your cart is empty."
        )
        return redirect("cart")

    total_amount = sum(
        item.course.price for item in cart_items
    )

    amount_paise = int(total_amount * 100)

    client = razorpay.Client(
        auth=(
            settings.RAZORPAY_KEY_ID,
            settings.RAZORPAY_KEY_SECRET
        )
    )

    order = client.order.create(
        data={
            "amount": amount_paise,
            "currency": "INR",
            "receipt": f"cart_{student.student_id}",
        }
    )

    Payment.objects.create(
        student=student,
        razorpay_order_id=order["id"],
        amount=total_amount,
        status="created",
    )

    context = {
        "student": student,
        "cart_items": cart_items,
        "total_amount": total_amount,
        "amount_paise": amount_paise,
        "amount_in_paise": amount_paise,
        "razorpay_key_id": settings.RAZORPAY_KEY_ID,
        "razorpay_order_id": order["id"],
    }

    return render(
        request,
        "checkout.html",
        context
    )

@csrf_exempt
def payment_callback(request):

    if request.method != "POST":
        return redirect("cart")

    payment_id = request.POST.get("razorpay_payment_id")
    order_id = request.POST.get("razorpay_order_id")
    signature = request.POST.get("razorpay_signature")

    if not payment_id or not order_id or not signature:
        messages.error(
            request,
            "Payment information is incomplete."
        )
        return redirect("cart")

    try:
        payment = Payment.objects.get(
            razorpay_order_id=order_id
        )
    except Payment.DoesNotExist:
        messages.error(
            request,
            "Payment order was not found."
        )
        return redirect("cart")

    client = razorpay.Client(
        auth=(
            settings.RAZORPAY_KEY_ID,
            settings.RAZORPAY_KEY_SECRET
        )
    )

    try:

        client.utility.verify_payment_signature({
            "razorpay_order_id": order_id,
            "razorpay_payment_id": payment_id,
            "razorpay_signature": signature,
        })

        payment.razorpay_payment_id = payment_id
        payment.razorpay_signature = signature
        payment.status = "verified"
        payment.save()

        cart_items = Cart.objects.filter(
            student=payment.student
        ).select_related("course")

        courses_to_enroll = [item.course for item in cart_items]

        for course in courses_to_enroll:
            Enrollment.objects.get_or_create(
                student=payment.student,
                course=course,
                defaults={
                    "status": "active"
                }
            )

        cart_items.delete()

        student = payment.student
        if student:
            if not student.email and request.user.is_authenticated and request.user.email:
                student.email = request.user.email
                student.save(update_fields=["email"])

            student.enrollment_date = timezone.now()
            student.save(update_fields=["enrollment_date"])
            Cart.objects.filter(student=student).delete()

            if not courses_to_enroll:
                recent_enrollments = Enrollment.objects.filter(student=student).select_related("course").order_by("-enrollment_date")[:5]
                courses_to_enroll = [enr.course for enr in recent_enrollments]

            first_course = courses_to_enroll[0] if courses_to_enroll else None

            try:
                send_payment_confirmation_email(student, payment, course=first_course)
            except Exception as mail_err:
                print(f"[PAYMENT CALLBACK] Warning: Payment confirmation email dispatch failed: {mail_err}")

            for course in courses_to_enroll:
                try:
                    send_enrollment_confirmation_email(student, course)
                except Exception as mail_err:
                    print(f"[PAYMENT CALLBACK] Warning: Enrollment confirmation email dispatch failed for {course.title}: {mail_err}")
                try:
                    create_user_notification(
                        request.user if request.user.is_authenticated else student,
                        f"Enrolled in {course.title}",
                        f"Your payment was verified and you now have full access to {course.title}.",
                        link=reverse("course_detail", args=[course.course_id]),
                    )
                except Exception:
                    pass

        messages.success(
            request,
            "Payment successful! Your payment has been verified."
        )

        return redirect("course_list")

    except razorpay.errors.SignatureVerificationError:

        payment.status = "failed"
        payment.save()

        messages.error(
            request,
            "Payment verification failed."
        )

        return redirect("cart")
    
    

def get_student_for_user(user):
    if not user or not user.is_authenticated:
        return None

    student = Student.objects.filter(email__iexact=user.email).first()
    if not student:
        role = get_user_role(user)
        if role == "student":
            student, _ = Student.objects.get_or_create(
                email=user.email,
                defaults={
                    "first_name": user.first_name or user.username,
                    "last_name": user.last_name or "",
                    "phone": "",
                    "address": "",
                    "enrollment_date": timezone.now(),
                }
            )
    return student

def get_instructor_for_user(user):
    if not user.is_authenticated:
        return None

    instructor = Instructor.objects.filter(email__iexact=user.email).first()
    if not instructor:
        profile = UserProfile.objects.filter(user=user).first()
        if profile and profile.role == "instructor":
            instructor, _ = Instructor.objects.get_or_create(
                email=user.email,
                defaults={
                    "first_name": user.first_name or user.username,
                    "last_name": user.last_name or "",
                    "phone": "",
                    "specialization": "General",
                }
            )
    return instructor

def instructor_required(view_func):
    @wraps(view_func)
    def _wrapped_view(request, *args, **kwargs):
        if not request.user.is_authenticated:
            messages.info(request, "Please log in to access the Instructor Portal.")
            return redirect("login")

        profile = UserProfile.objects.filter(user=request.user).first()
        if not profile or profile.role != "instructor":
            messages.error(request, "Access restricted. You must have an instructor account to view this page.")
            return redirect("dashboard")

        instructor = get_instructor_for_user(request.user)
        if not instructor:
            messages.error(request, "Could not initialize your instructor profile. Please contact support.")
            return redirect("dashboard")

        return view_func(request, *args, **kwargs)
    return _wrapped_view

@instructor_required
def instructor_courses_view(request):
    instructor = get_instructor_for_user(request.user)

    courses = Course.objects.filter(
        instructor=instructor
    ).annotate(
        active_enrollments=Count(
            "enrollments",
            filter=Q(enrollments__status__in=["active", "completed"])
        ),
        total_enrollments_count=Count(
            "enrollments",
            filter=Q(enrollments__status__in=["active", "completed"])
        ),
        quizzes_count=Count(
            "contents",
            filter=Q(contents__content_type="quiz"),
            distinct=True
        )
    ).order_by("-created_at")

    total_courses = courses.count()
    active_courses = courses.filter(is_active=True).count()
    inactive_courses = total_courses - active_courses

    total_enrollments = Enrollment.objects.filter(
        course__instructor=instructor,
        status__in=["active", "completed"]
    ).count()

    unique_students = Enrollment.objects.filter(
        course__instructor=instructor,
        status__in=["active", "completed"]
    ).values("student").distinct().count()

    total_quizzes = CourseContent.objects.filter(
        course__instructor=instructor,
        content_type="quiz"
    ).count()

    unread_messages_count = InstructorMessage.objects.filter(
        instructor=instructor,
        is_read=False
    ).count()

    inst_course_labels = [c.title[:20] + ("..." if len(c.title) > 20 else "") for c in courses]
    inst_course_enrollments = [c.active_enrollments for c in courses]

    inst_videos = CourseContent.objects.filter(course__instructor=instructor, content_type="video").count()
    inst_docs = CourseContent.objects.filter(course__instructor=instructor, content_type__in=["document", "article"]).count()
    inst_quizzes = total_quizzes
    inst_assignments = CourseContent.objects.filter(course__instructor=instructor, content_type="assignment").count()

    recent_student_activity = (
        Enrollment.objects.filter(course__instructor=instructor)
        .select_related("student", "course")
        .order_by("-enrollment_date")[:6]
    )
    recent_student_messages = (
        InstructorMessage.objects.filter(instructor=instructor)
        .select_related("course", "sender_user")
        .order_by("-created_at")[:6]
    )
    recent_student_feedbacks = (
        Feedback.objects.filter(course__instructor=instructor)
        .select_related("student", "course")
        .order_by("-created_at")[:8]
    )

    dashboard_notifications, dashboard_unread_notifications_count = _get_dashboard_notifications(
        request.user, limit=6
    )

    context = {
        "recent_student_activity": recent_student_activity,
        "recent_student_messages": recent_student_messages,
        "recent_student_feedbacks": recent_student_feedbacks,
        "instructor": instructor,
        "courses": courses,
        "total_courses": total_courses,
        "active_courses": active_courses,
        "inactive_courses": inactive_courses,
        "total_enrollments": total_enrollments,
        "unique_students": unique_students,
        "total_quizzes": total_quizzes,
        "unread_messages_count": unread_messages_count,
        "chart_course_labels": json.dumps(inst_course_labels),
        "chart_course_enrollments": json.dumps(inst_course_enrollments),
        "chart_curriculum_labels": json.dumps(["Video Lessons", "Documents & Notes", "Quizzes & Tests", "Assignments"]),
        "chart_curriculum_data": json.dumps([inst_videos, inst_docs, inst_quizzes, inst_assignments]),
        "dashboard_notifications": dashboard_notifications,
        "dashboard_unread_notifications_count": dashboard_unread_notifications_count,
    }

    return render(request, "instructor_courses.html", context)

@instructor_required
def instructor_messages_view(request):
   
    instructor = get_instructor_for_user(request.user)
    if not instructor:
        messages.error(request, "Instructor profile not found.")
        return redirect("dashboard")

    mark_read_id = request.POST.get("mark_read")
    if request.method == "POST" and mark_read_id:
        InstructorMessage.objects.filter(message_id=mark_read_id, instructor=instructor).update(is_read=True)
        messages.success(request, "Message marked as read.")
        return redirect("instructor_messages")

    if request.method == "POST" and request.POST.get("action") == "send_reply":
        message_id = request.POST.get("message_id")
        reply_text = request.POST.get("reply_text", "").strip()

        msg = get_object_or_404(InstructorMessage, message_id=message_id, instructor=instructor)

        if not reply_text or len(reply_text) < 5:
            messages.error(request, "Please enter a valid reply (at least 5 characters).")
        else:
            msg.reply_text = reply_text
            msg.replied_at = timezone.now()
            msg.is_read = True
            msg.save()

            try:
                subject_line = f"[EduLearn] Instructor {instructor.full_name} replied to: {msg.subject}"
                body = (
                    f"Hello {msg.sender_name},\n\n"
                    f"Instructor {instructor.full_name} has replied to your inquiry regarding "
                    f"'{msg.course.title if msg.course else 'your inquiry'}':\n\n"
                    f"--- Your Question ---\n{msg.message}\n\n"
                    f"--- Instructor's Reply ---\n{reply_text}\n\n"
                    f"---\n"
                    f"Best regards,\nEduLearn Platform\n"
                )
                send_mail(
                    subject=subject_line,
                    message=body,
                    from_email=getattr(settings, "DEFAULT_FROM_EMAIL", "noreply@edulearn.local"),
                    recipient_list=[msg.sender_email],
                    fail_silently=True,
                )
            except Exception:
                pass

            messages.success(request, f"Your reply was sent to {msg.sender_name} ({msg.sender_email}) successfully!")
            return redirect("instructor_messages")

    messages_qs = InstructorMessage.objects.filter(instructor=instructor).select_related("course", "sender_user").order_by("-created_at")
    unread_count = messages_qs.filter(is_read=False).count()

    filter_status = request.GET.get("status", "all")
    if filter_status == "unread":
        messages_qs = messages_qs.filter(is_read=False)
    elif filter_status == "read":
        messages_qs = messages_qs.filter(is_read=True)
    elif filter_status == "replied":
        messages_qs = messages_qs.exclude(reply_text="")

    paginator = Paginator(messages_qs, 15)
    page_number = request.GET.get("page")
    page_obj = paginator.get_page(page_number)

    context = {
        "instructor": instructor,
        "instructor_messages": page_obj,
        "page_obj": page_obj,
        "total_messages": messages_qs.count(),
        "unread_count": unread_count,
        "filter_status": filter_status,
    }
    return render(request, "instructor_messages.html", context)

@instructor_required
def instructor_message_reply_view(request, message_id):
    instructor = get_instructor_for_user(request.user)
    if not instructor:
        messages.error(request, "Instructor profile not found.")
        return redirect("dashboard")

    msg = get_object_or_404(InstructorMessage, message_id=message_id, instructor=instructor)

    if not msg.is_read:
        msg.is_read = True
        msg.save(update_fields=["is_read"])

    if request.method == "POST":
        form = InstructorReplyForm(request.POST)
        if form.is_valid():
            reply_text = form.cleaned_data["reply_text"]
            msg.reply_text = reply_text
            msg.replied_at = timezone.now()
            msg.is_read = True
            msg.save()

            try:
                subject_line = f"[EduLearn] Instructor {instructor.full_name} replied to: {msg.subject}"
                body = (
                    f"Hello {msg.sender_name},\n\n"
                    f"Instructor {instructor.full_name} has replied to your inquiry:\n\n"
                    f"--- Your Question ---\n{msg.message}\n\n"
                    f"--- Instructor's Reply ---\n{reply_text}\n\n"
                    f"---\n"
                    f"Best regards,\nEduLearn Platform\n"
                )
                send_mail(
                    subject=subject_line,
                    message=body,
                    from_email=getattr(settings, "DEFAULT_FROM_EMAIL", "noreply@edulearn.local"),
                    recipient_list=[msg.sender_email],
                    fail_silently=True,
                )
            except Exception:
                pass

            messages.success(request, f"Your reply was sent to {msg.sender_name} ({msg.sender_email}) successfully!")
            return redirect("instructor_messages")
        else:
            messages.error(request, "Please enter a valid reply.")
    else:
        form = InstructorReplyForm(initial={"reply_text": msg.reply_text} if msg.reply_text else None)

    context = {
        "instructor": instructor,
        "msg": msg,
        "form": form,
    }
    return render(request, "instructor_message_reply.html", context)

@instructor_required
def instructor_course_create_view(request):
    instructor = get_instructor_for_user(request.user)

    if request.method == "POST":
        form = CourseForm(request.POST)
        if form.is_valid():
            course = form.save(commit=False)
            course.instructor = instructor
            course.save()
            messages.success(request, f'Course "{course.title}" was created successfully!')
            return redirect("instructor_courses")
        else:
            messages.error(request, "Failed to create course. Please review the highlighted errors below.")
    else:
        form = CourseForm()

    return render(
        request,
        "instructor_course_form.html",
        {
            "form": form,
            "title": "Create New Course",
            "subtitle": "Add a new course to your curriculum and make it available for students.",
            "is_edit": False,
            "instructor": instructor,
        }
    )

def can_manage_course(user, course):
    if not user.is_authenticated:
        return False, None
    if user.is_staff or user.is_superuser:
        return True, None
    profile = UserProfile.objects.filter(user=user).first()
    if profile and profile.role == "admin":
        return True, None
    if profile and profile.role == "instructor":
        instructor = get_instructor_for_user(user)
        if instructor and course.instructor == instructor:
            return True, instructor
    return False, None

@login_required
def instructor_course_edit_view(request, course_id):

    course = get_object_or_404(Course, course_id=course_id)

    allowed, instructor = can_manage_course(request.user, course)
    if not allowed:
        messages.error(request, "Unauthorized: You can only edit courses that belong to you.")
        return redirect("instructor_courses")

    if request.method == "POST":
        form = CourseForm(request.POST, instance=course)
        if form.is_valid():
            updated_course = form.save(commit=False)
            if not updated_course.instructor and instructor:
                updated_course.instructor = instructor
            updated_course.save()
            messages.success(request, f'Course "{course.title}" was updated successfully!')
            
            profile = UserProfile.objects.filter(user=request.user).first()
            if profile and profile.role == "instructor":
                return redirect("instructor_courses")
            return redirect("course_detail", course_id=course.course_id)
        else:
            messages.error(request, "Failed to update course. Please review the highlighted errors below.")
    else:
        form = CourseForm(instance=course)

    return render(
        request,
        "instructor_course_form.html",
        {
            "form": form,
            "course": course,
            "title": f"Edit Course: {course.title}",
            "subtitle": "Update details, syllabus description, duration, pricing, and availability.",
            "is_edit": True,
            "instructor": course.instructor or instructor,
        }
    )

@login_required
def instructor_course_delete_view(request, course_id):

    course = get_object_or_404(Course, course_id=course_id)

    allowed, instructor = can_manage_course(request.user, course)
    if not allowed:
        messages.error(request, "Unauthorized: You can only delete courses that belong to you.")
        return redirect("instructor_courses")

    enrolled_count = course.enrollments.filter(status__in=["active", "completed"]).count()

    if request.method == "POST":
        title = course.title
        course.delete()
        messages.success(request, f'Course "{title}" was deleted permanently.')
        
        profile = UserProfile.objects.filter(user=request.user).first()
        if profile and profile.role == "instructor":
            return redirect("instructor_courses")
        return redirect("course_list")

    return render(
        request,
        "instructor_course_confirm_delete.html",
        {
            "course": course,
            "instructor": course.instructor or instructor,
            "enrolled_count": enrolled_count,
        }
    )

course_create_view = instructor_course_create_view
course_add_view = instructor_course_create_view
course_update_view = instructor_course_edit_view
course_edit_view = instructor_course_edit_view
course_delete_view = instructor_course_delete_view

@login_required
def course_manage_all_view(request):
    role = get_user_role(request.user)
    is_admin = is_admin_user(request.user)
    instructor = get_instructor_for_user(request.user)

    if not is_admin and not instructor and role != "instructor":
        messages.error(request, "Access restricted: Course management is available for faculty instructors and administrators.")
        return redirect("course_list")

    courses_qs = Course.objects.select_related("instructor").annotate(
        lessons_count=Count("contents", distinct=True),
        active_enrollments=Count(
            "enrollments",
            filter=Q(enrollments__status__in=["active", "completed"]),
            distinct=True
        )
    ).order_by("-created_at")

    search_query = request.GET.get("q", "").strip()
    category_filter = request.GET.get("category", "").strip()
    status_filter = request.GET.get("status", "all").strip().lower()
    scope_filter = request.GET.get("scope", "all").strip().lower()

    if search_query:
        courses_qs = courses_qs.filter(
            Q(title__icontains=search_query) |
            Q(category__icontains=search_query) |
            Q(instructor__first_name__icontains=search_query) |
            Q(instructor__last_name__icontains=search_query) |
            Q(instructor__email__icontains=search_query)
        )

    if category_filter:
        courses_qs = courses_qs.filter(category=category_filter)

    if status_filter == "active":
        courses_qs = courses_qs.filter(is_active=True)
    elif status_filter == "inactive":
        courses_qs = courses_qs.filter(is_active=False)

    if scope_filter == "mine" and instructor:
        courses_qs = courses_qs.filter(instructor=instructor)

    courses_list = list(courses_qs)
    for c in courses_list:
        if is_admin:
            c.user_can_manage = True
        elif instructor and c.instructor_id == instructor.instructor_id:
            c.user_can_manage = True
        else:
            c.user_can_manage = False

    paginator = Paginator(courses_list, 10)
    page_number = request.GET.get("page")
    page_obj = paginator.get_page(page_number)

    context = {
        "courses": page_obj,
        "page_obj": page_obj,
        "search_query": search_query,
        "category_filter": category_filter,
        "status_filter": status_filter,
        "scope_filter": scope_filter,
        "categories": Course.CATEGORY_CHOICES,
        "total_courses_count": Course.objects.count(),
        "active_courses_count": Course.objects.filter(is_active=True).count(),
        "draft_courses_count": Course.objects.filter(is_active=False).count(),
        "total_instructors_count": Instructor.objects.count(),
        "total_enrollments_count": Enrollment.objects.filter(status__in=["active", "completed"]).count(),
        "is_admin": is_admin,
        "has_instructor_profile": bool(instructor),
    }
    return render(request, "course_manage_all.html", context)

@login_required
def course_content_manage_view(request, course_id):

    course = get_object_or_404(Course, course_id=course_id)
    allowed, instructor = can_manage_course(request.user, course)
    if not allowed:
        messages.error(request, "Unauthorized: You can only manage content for your own courses.")
        return redirect("instructor_courses")

    contents = course.contents.all().order_by("order", "content_id")
    total_lessons = contents.count()
    video_count = contents.filter(content_type="video").count()
    document_count = contents.filter(
        Q(content_type__in=["document", "article"]) |
        (Q(notes_file__isnull=False) & ~Q(notes_file=""))
    ).distinct().count()
    preview_count = contents.filter(is_free_preview=True).count()
    notes_count = contents.filter(notes_file__isnull=False).exclude(notes_file="").count()

    return render(
        request,
        "course_content_manage.html",
        {
            "course": course,
            "contents": contents,
            "instructor": course.instructor or instructor,
            "total_lessons": total_lessons,
            "video_count": video_count,
            "document_count": document_count,
            "preview_count": preview_count,
            "notes_count": notes_count,
        }
    )

@login_required
def course_content_add_view(request, course_id):
   
    course = get_object_or_404(Course, course_id=course_id)
    allowed, instructor = can_manage_course(request.user, course)
    if not allowed:
        messages.error(request, "Unauthorized: You can only add content to your own courses.")
        return redirect("instructor_courses")

    if request.method == "POST":
        form = CourseContentForm(request.POST, request.FILES)
        if form.is_valid():
            content = form.save(commit=False)
            content.course = course
            content.save()
            messages.success(request, f'Lesson "{content.title}" was added successfully with your uploaded materials!')
            return redirect("course_content_manage", course_id=course.course_id)
        else:
            messages.error(request, "Failed to add lesson. Please review the highlighted errors below.")
    else:
        next_order = course.contents.count() + 1
        form = CourseContentForm(initial={"order": next_order})

    return render(
        request,
        "course_content_form.html",
        {
            "form": form,
            "course": course,
            "title": f"Upload Notes & Videos: {course.title}",
            "subtitle": "Add downloadable notes files (PDF, DOCX), lecture video URLs, and study materials.",
            "is_edit": False,
        }
    )

@login_required
def course_content_edit_view(request, content_id):

    content = get_object_or_404(CourseContent, content_id=content_id)
    course = content.course
    allowed, instructor = can_manage_course(request.user, course)
    if not allowed:
        messages.error(request, "Unauthorized: You can only edit content for your own courses.")
        return redirect("instructor_courses")

    if request.method == "POST":
        form = CourseContentForm(request.POST, request.FILES, instance=content)
        if form.is_valid():
            form.save()
            messages.success(request, f'Lesson "{content.title}" updated successfully with your changes!')
            return redirect("course_content_manage", course_id=course.course_id)
        else:
            messages.error(request, "Failed to update lesson. Please review the highlighted errors below.")
    else:
        form = CourseContentForm(instance=content)

    return render(
        request,
        "course_content_form.html",
        {
            "form": form,
            "course": course,
            "content": content,
            "title": f"Edit Lesson: {content.title}",
            "subtitle": f"Update syllabus content for {course.title}.",
            "is_edit": True,
        }
    )

@login_required
def course_content_delete_view(request, content_id):
    
    content = get_object_or_404(CourseContent, content_id=content_id)
    course = content.course
    allowed, instructor = can_manage_course(request.user, course)
    if not allowed:
        messages.error(request, "Unauthorized: You can only delete content for your own courses.")
        return redirect("instructor_courses")

    if request.method == "POST":
        title = content.title
        course_id = course.course_id
        content.delete()
        messages.success(request, f'Lesson "{title}" was deleted.')
        return redirect("course_content_manage", course_id=course_id)

    return render(
        request,
        "course_content_confirm_delete.html",
        {
            "course": course,
            "content": content,
        }
    )

@login_required
def course_content_reorder_view(request, content_id, direction):
  
    content = get_object_or_404(CourseContent, content_id=content_id)
    course = content.course
    allowed, instructor = can_manage_course(request.user, course)
    if not allowed:
        messages.error(request, "Unauthorized: You can only reorder lessons for your own courses.")
        return redirect("instructor_courses")

    items = list(course.contents.all().order_by("order", "content_id"))
    for idx, item in enumerate(items, start=1):
        if item.order != idx:
            item.order = idx
            item.save(update_fields=["order"])

    try:
        current_index = [item.content_id for item in items].index(content.content_id)
    except ValueError:
        return redirect("course_content_manage", course_id=course.course_id)

    if direction == "up" and current_index > 0:
        prev_item = items[current_index - 1]
        prev_item.order, content.order = content.order, prev_item.order
        prev_item.save(update_fields=["order"])
        content.save(update_fields=["order"])
        messages.success(request, f'Lesson "{content.title}" moved up.')
    elif direction == "down" and current_index < len(items) - 1:
        next_item = items[current_index + 1]
        next_item.order, content.order = content.order, next_item.order
        next_item.save(update_fields=["order"])
        content.save(update_fields=["order"])
        messages.success(request, f'Lesson "{content.title}" moved down.')

    return redirect("course_content_manage", course_id=course.course_id)

course_upload_notes_view = course_content_add_view
course_upload_material_view = course_content_add_view

@admin_required
def admin_dashboard_view(request):
 
    total_students = Student.objects.count()
    total_instructors = Instructor.objects.count()
    total_courses = Course.objects.count()
    active_courses = Course.objects.filter(is_active=True).count()
    inactive_courses = Course.objects.filter(is_active=False).count()

    total_enrollments = Enrollment.objects.count()
    active_enrollments = Enrollment.objects.filter(status="active").count()
    completed_enrollments = Enrollment.objects.filter(status="completed").count()
    cancelled_enrollments = Enrollment.objects.filter(status="cancelled").count()

    total_payments = Payment.objects.count()
    paid_payments = Payment.objects.filter(status__in=["paid", "verified", "captured", "success", "completed"])
    total_revenue = paid_payments.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    total_users = User.objects.count()

    recent_enrollments = (
        Enrollment.objects.select_related("student", "course", "course__instructor")
        .order_by("-enrollment_date")[:8]
    )
    recent_payments = (
        Payment.objects.select_related("student")
        .order_by("-created_at")[:8]
    )
    recent_courses = (
        Course.objects.select_related("instructor")
        .annotate(
            enrolled_count=Count(
                "enrollments",
                filter=Q(enrollments__status__in=["active", "completed"]),
                distinct=True,
            )
        )
        .order_by("-created_at")[:6]
    )
    recent_students = (
        Student.objects.annotate(
            enrolled_count=Count(
                "enrollments",
                filter=Q(enrollments__status__in=["active", "completed"]),
                distinct=True,
            )
        )
        .order_by("-student_id")[:6]
    )
    recent_instructors = (
        Instructor.objects.annotate(
            courses_count=Count("course", distinct=True),
            students_count=Count(
                "course__enrollments",
                filter=Q(course__enrollments__status__in=["active", "completed"]),
                distinct=True,
            ),
        )
        .order_by("-instructor_id")[:6]
    )

    recent_student_messages = (
        InstructorMessage.objects.select_related("instructor", "course", "sender_user")
        .order_by("-created_at")[:6]
    )

    category_map = dict(Course.CATEGORY_CHOICES)
    categories_qs = Course.objects.values("category").annotate(count=Count("course_id")).order_by("-count")
    chart_cat_labels = [category_map.get(c["category"], c["category"].replace("_", " ").title()) for c in categories_qs]
    chart_cat_data = [c["count"] for c in categories_qs]

    chart_status_labels = ["Active", "Completed", "Cancelled"]
    chart_status_data = [active_enrollments, completed_enrollments, cancelled_enrollments]

    top_courses_qs = (
        Course.objects.filter(is_active=True)
        .annotate(enrolled_num=Count("enrollments", filter=Q(enrollments__status__in=["active", "completed"])))
        .order_by("-enrolled_num", "course_id")[:5]
    )
    chart_top_courses_labels = [c.title[:22] + ("..." if len(c.title) > 22 else "") for c in top_courses_qs]
    chart_top_courses_data = [c.enrolled_num for c in top_courses_qs]

    now = timezone.now()
    chart_monthly_labels = []
    chart_monthly_enrollments = []
    chart_monthly_revenue = []

    for i in range(5, -1, -1):
        y = now.year
        m = now.month - i
        while m <= 0:
            m += 12
            y -= 1

        start = timezone.make_aware(datetime.datetime(y, m, 1))
        if m == 12:
            end = timezone.make_aware(datetime.datetime(y + 1, 1, 1))
        else:
            end = timezone.make_aware(datetime.datetime(y, m + 1, 1))

        chart_monthly_labels.append(start.strftime("%b %Y"))
        enr_count = Enrollment.objects.filter(enrollment_date__gte=start, enrollment_date__lt=end).count()
        chart_monthly_enrollments.append(enr_count)
        rev = Payment.objects.filter(
            status__in=["paid", "verified", "captured", "success", "completed"],
            created_at__gte=start,
            created_at__lt=end
        ).aggregate(s=Sum("amount"))["s"] or Decimal("0.00")
        chart_monthly_revenue.append(float(rev))

    context = {
        "total_students": total_students,
        "total_instructors": total_instructors,
        "total_courses": total_courses,
        "active_courses": active_courses,
        "inactive_courses": inactive_courses,
        "total_enrollments": total_enrollments,
        "active_enrollments": active_enrollments,
        "completed_enrollments": completed_enrollments,
        "cancelled_enrollments": cancelled_enrollments,
        "total_payments": total_payments,
        "paid_payments_count": paid_payments.count(),
        "total_revenue": total_revenue,
        "total_users": total_users,
        "recent_enrollments": recent_enrollments,
        "recent_payments": recent_payments,
        "recent_courses": recent_courses,
        "recent_students": recent_students,
        "recent_instructors": recent_instructors,
        "active_tab": "dashboard",
        "chart_monthly_labels": json.dumps(chart_monthly_labels),
        "chart_monthly_enrollments": json.dumps(chart_monthly_enrollments),
        "chart_monthly_revenue": json.dumps(chart_monthly_revenue),
        "chart_cat_labels": json.dumps(chart_cat_labels),
        "chart_cat_data": json.dumps(chart_cat_data),
        "chart_status_labels": json.dumps(chart_status_labels),
        "chart_status_data": json.dumps(chart_status_data),
        "chart_top_courses_labels": json.dumps(chart_top_courses_labels),
        "chart_top_courses_data": json.dumps(chart_top_courses_data),
        "recent_student_messages": recent_student_messages,
    }
    return render(request, "admin_dashboard.html", context)

@admin_required
def admin_students_view(request):
   
    q = request.GET.get("q", "").strip()
    status_filter = request.GET.get("status", "all").strip().lower()
    sort_by = request.GET.get("sort", "recent").strip().lower()

    students_qs = Student.objects.annotate(
        enrollments_count=Count("enrollments", distinct=True),
        paid_total=Coalesce(
            Sum(
                "payments__amount",
                filter=Q(payments__status__in=["paid", "verified", "captured", "success", "completed"])
            ),
            Value(Decimal("0.00")),
            output_field=DecimalField()
        )
    )

    if q:
        students_qs = students_qs.filter(
            Q(first_name__icontains=q) |
            Q(last_name__icontains=q) |
            Q(email__icontains=q) |
            Q(phone__icontains=q)
        )

    students_list = list(students_qs)
    all_users = list(User.objects.all())
    user_email_map = {u.email.strip().lower(): u for u in all_users if u.email}
    user_name_map = {u.username.strip().lower(): u for u in all_users}

    for s in students_list:
        s_email = s.email.strip().lower() if s.email else ""
        s_name = s.first_name.strip().lower() if s.first_name else ""
        linked_u = user_email_map.get(s_email) if s_email else None
        if not linked_u and s_name:
            linked_u = user_name_map.get(s_name)
        s.linked_user = linked_u
        s.is_active = linked_u.is_active if linked_u else True

    if status_filter == "active":
        students_list = [s for s in students_list if s.is_active]
    elif status_filter == "inactive":
        students_list = [s for s in students_list if not s.is_active]

    if sort_by == "name_asc":
        students_list.sort(key=lambda s: (s.first_name.lower(), s.last_name.lower()))
    elif sort_by == "name_desc":
        students_list.sort(key=lambda s: (s.first_name.lower(), s.last_name.lower()), reverse=True)
    elif sort_by == "oldest":
        students_list.sort(key=lambda s: s.student_id)
    elif sort_by == "enrollments_desc":
        students_list.sort(key=lambda s: s.enrollments_count or 0, reverse=True)
    elif sort_by == "paid_desc":
        students_list.sort(key=lambda s: s.paid_total or Decimal("0.00"), reverse=True)
    else:  # "recent" default
        students_list.sort(key=lambda s: s.student_id, reverse=True)

    context = {
        "students": students_list,
        "total_count": Student.objects.count(),
        "search_query": q,
        "status_filter": status_filter,
        "sort_by": sort_by,
        "active_tab": "students",
    }
    return render(request, "admin_students.html", context)

@admin_required
def admin_instructors_view(request):
  
    q = request.GET.get("q", "").strip()
    status_filter = request.GET.get("status", "all").strip().lower()
    sort_by = request.GET.get("sort", "recent").strip().lower()

    instructors_qs = Instructor.objects.annotate(
        courses_count=Count("course", distinct=True),
        students_count=Count("course__enrollments", filter=Q(course__enrollments__status__in=["active", "completed"]), distinct=True)
    )

    if q:
        instructors_qs = instructors_qs.filter(
            Q(first_name__icontains=q) |
            Q(last_name__icontains=q) |
            Q(email__icontains=q) |
            Q(phone__icontains=q) |
            Q(specialization__icontains=q)
        )

    instructors_list = list(instructors_qs)
    all_users = list(User.objects.all())
    user_email_map = {u.email.strip().lower(): u for u in all_users if u.email}
    user_name_map = {u.username.strip().lower(): u for u in all_users}

    for i in instructors_list:
        i_email = i.email.strip().lower() if i.email else ""
        i_name = i.first_name.strip().lower() if i.first_name else ""
        linked_u = user_email_map.get(i_email) if i_email else None
        if not linked_u and i_name:
            linked_u = user_name_map.get(i_name)
        i.linked_user = linked_u
        i.is_active = linked_u.is_active if linked_u else True

    if status_filter == "active":
        instructors_list = [i for i in instructors_list if i.is_active]
    elif status_filter == "inactive":
        instructors_list = [i for i in instructors_list if not i.is_active]

    if sort_by == "name_asc":
        instructors_list.sort(key=lambda i: (i.first_name.lower(), i.last_name.lower()))
    elif sort_by == "name_desc":
        instructors_list.sort(key=lambda i: (i.first_name.lower(), i.last_name.lower()), reverse=True)
    elif sort_by == "oldest":
        instructors_list.sort(key=lambda i: i.instructor_id)
    elif sort_by == "courses_desc":
        instructors_list.sort(key=lambda i: i.courses_count or 0, reverse=True)
    elif sort_by == "students_desc":
        instructors_list.sort(key=lambda i: i.students_count or 0, reverse=True)
    else:  # "recent" default
        instructors_list.sort(key=lambda i: i.instructor_id, reverse=True)

    context = {
        "instructors": instructors_list,
        "total_count": Instructor.objects.count(),
        "search_query": q,
        "status_filter": status_filter,
        "sort_by": sort_by,
        "active_tab": "instructors",
    }
    return render(request, "admin_instructors.html", context)

@admin_required
def admin_user_toggle_status_view(request, user_id):
    """
    Toggles the is_active status of a user (deactivate or reactivate).
    Includes safety checks preventing an administrator from deactivating themselves.
    """
    target_user = get_object_or_404(User, id=user_id)

    if target_user.id == request.user.id:
        messages.error(request, "Security safeguard: You cannot deactivate your own administrative account.")
        referer = request.META.get("HTTP_REFERER")
        return redirect(referer if referer else "admin_dashboard")

    target_user.is_active = not target_user.is_active
    target_user.save(update_fields=["is_active"])

    status_str = "reactivated (active)" if target_user.is_active else "deactivated (suspended)"
    messages.success(
        request,
        f'User account "{target_user.username}" ({target_user.email}) has been successfully {status_str}.'
    )

    referer = request.META.get("HTTP_REFERER")
    return redirect(referer if referer else "admin_dashboard")

@admin_required
def admin_student_delete_view(request, student_id):

    student = get_object_or_404(Student, student_id=student_id)
    student_name = f"{student.first_name} {student.last_name}".strip()
    student_email = student.email.strip() if student.email else ""

    linked_user = None
    if student_email:
        linked_user = User.objects.filter(email__iexact=student_email).first()
    if not linked_user and student.first_name:
        linked_user = User.objects.filter(username__iexact=student.first_name).first()

    if linked_user:
        if linked_user.is_superuser or linked_user == request.user:
            messages.error(request, "Security safeguard: You cannot delete a superuser or your own administrative account.")
            return redirect("admin_students")
        profile = UserProfile.objects.filter(user=linked_user).first()
        if profile and profile.role == "admin":
            messages.error(request, "Security safeguard: You cannot delete an administrator account through the student directory.")
            return redirect("admin_students")

    student.delete()

    if linked_user:
        linked_user.delete()

    messages.success(
        request,
        f'Student "{student_name}" ({student_email or "No email"}) was successfully deleted from the platform.'
    )
    return redirect("admin_students")

@admin_required
def admin_instructor_delete_view(request, instructor_id):
 
    instructor = get_object_or_404(Instructor, instructor_id=instructor_id)
    instructor_name = instructor.full_name
    instructor_email = instructor.email.strip() if instructor.email else ""

    linked_user = None
    if instructor_email:
        linked_user = User.objects.filter(email__iexact=instructor_email).first()
    if not linked_user and instructor.first_name:
        linked_user = User.objects.filter(username__iexact=instructor.first_name).first()

    if linked_user:
        if linked_user.is_superuser or linked_user == request.user:
            messages.error(request, "Security safeguard: You cannot delete a superuser or your own administrative account.")
            return redirect("admin_instructors")
        profile = UserProfile.objects.filter(user=linked_user).first()
        if profile and profile.role == "admin":
            messages.error(request, "Security safeguard: You cannot delete an administrator account through the instructor directory.")
            return redirect("admin_instructors")

    instructor.delete()

    if linked_user:
        linked_user.delete()

    messages.success(
        request,
        f'Instructor "{instructor_name}" ({instructor_email or "No email"}) was successfully deleted from the platform.'
    )
    return redirect("admin_instructors")

@admin_required
def admin_courses_view(request):
 
    q = request.GET.get("q", "").strip()
    status_filter = request.GET.get("status", "all").strip().lower()
    category_filter = request.GET.get("category", "all").strip()
    sort_by = request.GET.get("sort", "recent").strip().lower()

    courses_qs = Course.objects.select_related("instructor").annotate(
        active_enrollments=Count("enrollments", filter=Q(enrollments__status__in=["active", "completed"]), distinct=True),
        lessons_count=Count("contents", distinct=True)
    )

    if status_filter == "active":
        courses_qs = courses_qs.filter(is_active=True)
    elif status_filter == "inactive":
        courses_qs = courses_qs.filter(is_active=False)

    if category_filter and category_filter != "all":
        courses_qs = courses_qs.filter(category=category_filter)

    if q:
        courses_qs = courses_qs.filter(
            Q(title__icontains=q) |
            Q(category__icontains=q) |
            Q(description__icontains=q) |
            Q(instructor__first_name__icontains=q) |
            Q(instructor__last_name__icontains=q)
        )

    if sort_by == "title_asc":
        courses_qs = courses_qs.order_by("title")
    elif sort_by == "price_asc":
        courses_qs = courses_qs.order_by("price")
    elif sort_by == "price_desc":
        courses_qs = courses_qs.order_by("-price")
    elif sort_by == "oldest":
        courses_qs = courses_qs.order_by("created_at")
    elif sort_by == "enrollments_desc":
        courses_qs = courses_qs.order_by("-active_enrollments", "-created_at")
    else:  # "recent" default
        courses_qs = courses_qs.order_by("-created_at")

    context = {
        "courses": courses_qs,
        "total_count": courses_qs.count(),
        "active_courses_count": Course.objects.filter(is_active=True).count(),
        "inactive_courses_count": Course.objects.filter(is_active=False).count(),
        "status_filter": status_filter,
        "category_filter": category_filter,
        "categories": Course.CATEGORY_CHOICES,
        "sort_by": sort_by,
        "search_query": q,
        "active_tab": "courses",
    }
    return render(request, "admin_courses.html", context)

@admin_required
def admin_course_toggle_status_view(request, course_id):
  
    course = get_object_or_404(Course, course_id=course_id)
    course.is_active = not course.is_active
    course.save(update_fields=["is_active"])
    status_label = "Active (Published)" if course.is_active else "Draft (Hidden)"
    messages.success(request, f'Course "{course.title}" status changed to {status_label}.')
    return redirect("admin_courses")

@admin_required
def admin_enrollments_view(request):
  
    q = request.GET.get("q", "").strip()
    status_filter = request.GET.get("status", "all")

    enrollments_qs = Enrollment.objects.select_related(
        "student", "course", "course__instructor"
    ).order_by("-enrollment_date")

    if status_filter in ["active", "completed", "cancelled"]:
        enrollments_qs = enrollments_qs.filter(status=status_filter)

    if q:
        enrollments_qs = enrollments_qs.filter(
            Q(student__first_name__icontains=q) |
            Q(student__last_name__icontains=q) |
            Q(student__email__icontains=q) |
            Q(course__title__icontains=q)
        )

    context = {
        "enrollments": enrollments_qs,
        "total_count": Enrollment.objects.count(),
        "active_count": Enrollment.objects.filter(status="active").count(),
        "completed_count": Enrollment.objects.filter(status="completed").count(),
        "cancelled_count": Enrollment.objects.filter(status="cancelled").count(),
        "status_filter": status_filter,
        "search_query": q,
        "active_tab": "enrollments",
    }
    return render(request, "admin_enrollments.html", context)

@admin_required
def admin_enrollment_update_status_view(request, enrollment_id, new_status):
   
    enrollment = get_object_or_404(Enrollment, enrollment_id=enrollment_id)
    if new_status in ["active", "completed", "cancelled"]:
        old_status = enrollment.status
        enrollment.status = new_status
        enrollment.save(update_fields=["status"])
        messages.success(request, f'Enrollment #{enrollment.enrollment_id} updated to {new_status.title()}.')

        if new_status == "completed" and old_status != "completed":
            try:
                send_course_completion_email(enrollment.student, enrollment.course)
            except Exception as mail_err:
                print(f"[ENROLLMENT STATUS] Warning: Course completion email dispatch failed: {mail_err}")
    else:
        messages.error(request, f'Invalid status choice: {new_status}')
    return redirect("admin_enrollments")

@admin_required
def admin_payments_view(request):
 
    q = request.GET.get("q", "").strip()
    status_filter = request.GET.get("status", "all")

    payments_qs = Payment.objects.select_related("student").order_by("-created_at")

    paid_statuses = ["paid", "verified", "captured", "success", "completed"]

    if status_filter in ["paid", "verified"]:
        payments_qs = payments_qs.filter(status__in=paid_statuses)
    elif status_filter != "all":
        payments_qs = payments_qs.filter(status__iexact=status_filter)

    if q:
        payments_qs = payments_qs.filter(
            Q(razorpay_order_id__icontains=q) |
            Q(razorpay_payment_id__icontains=q) |
            Q(student__email__icontains=q) |
            Q(student__first_name__icontains=q) |
            Q(student__last_name__icontains=q)
        )

    total_volume = Payment.objects.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    paid_volume = Payment.objects.filter(status__in=paid_statuses).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    total_tx = Payment.objects.count()
    paid_tx = Payment.objects.filter(status__in=paid_statuses).count()

    context = {
        "payments": payments_qs,
        "total_count": payments_qs.count(),
        "total_volume": total_volume,
        "paid_volume": paid_volume,
        "total_tx": total_tx,
        "paid_tx": paid_tx,
        "status_filter": status_filter,
        "search_query": q,
        "active_tab": "payments",
    }
    return render(request, "admin_payments.html", context)

def about_view(request):
    context = {
        "total_categories": len(Course.CATEGORY_CHOICES),
        **get_platform_stats_context(),
    }
    return render(request, "about.html", context)


def help_center_view(request):
    return render(request, "help_center.html")

def privacy_policy_view(request):
    return render(request, "privacy_policy.html")

def terms_of_service_view(request):
    return render(request, "terms_of_service.html")


@login_required
def course_content_quiz_dispatch_view(request, content_id):
    content = get_object_or_404(CourseContent.objects.select_related("course"), content_id=content_id)
    quiz = content.linked_quiz
    if not quiz:
        quiz = Quiz.objects.create(
            course=content.course,
            title=content.title,
            description=content.description or f"Assessment for {content.title}",
            content=content,
            pass_percentage=60,
            time_limit_minutes=15,
            max_attempts=3,
            is_active=True
        )
        if quiz.questions.count() == 0:
            Question.objects.create(
                quiz=quiz,
                question_text=f"Which principle is essential when studying {content.title}?",
                question_type="multiple_choice",
                option_a="Thorough conceptual understanding and continuous hands-on practice",
                option_b="Skipping foundational lessons without review",
                option_c="Memorizing syntax without understanding principles",
                option_d="Ignoring documentation and project requirements",
                correct_answer="A",
                explanation="Conceptual comprehension combined with practical execution produces the highest retention and skill mastery.",
                marks=1,
                order=1
            )
    return redirect("quiz_attempt", quiz_id=quiz.quiz_id)


@login_required
def quiz_attempt_view(request, quiz_id):
    quiz = get_object_or_404(Quiz.objects.select_related("course"), quiz_id=quiz_id)
    course = quiz.course

    is_admin = is_admin_user(request.user)
    is_instructor = False
    instructor = get_instructor_for_user(request.user)
    if instructor and (course.instructor == instructor or course.instructor is None):
        is_instructor = True

    is_free_preview = False
    if quiz.content and quiz.content.is_free_preview:
        is_free_preview = True

    student = get_student_for_user(request.user)
    is_enrolled = False
    if student:
        is_enrolled = Enrollment.objects.filter(
            student=student,
            course=course,
            status__in=["active", "completed"]
        ).exists()

    if not (is_enrolled or is_admin or is_instructor or is_free_preview):
        messages.error(request, f"You must be enrolled in '{course.title}' to attempt this quiz.")
        return redirect("course_detail", course_id=course.course_id)

    if not student:
        student, _ = Student.objects.get_or_create(
            email=request.user.email,
            defaults={
                "first_name": request.user.first_name or request.user.username,
                "last_name": request.user.last_name or "",
            }
        )

    existing_attempts = QuizAttempt.objects.filter(quiz=quiz, student=student).order_by("-completed_at")
    attempt_count = existing_attempts.count()

    if quiz.max_attempts > 0 and attempt_count >= quiz.max_attempts and not (is_admin or is_instructor):
        messages.warning(
            request,
            f"You have reached the maximum allowed attempts ({quiz.max_attempts}) for this quiz."
        )
        latest_attempt = existing_attempts.first()
        if latest_attempt:
            return redirect("quiz_result", attempt_id=latest_attempt.attempt_id)
        return redirect("course_detail", course_id=course.course_id)

    questions = quiz.questions.all().order_by("order", "question_id")

    if request.method == "POST":
        if questions.count() == 0:
            messages.error(request, "This quiz currently has no questions.")
            return redirect("course_detail", course_id=course.course_id)

        earned_score = Decimal("0.00")
        total_marks = Decimal("0.00")
        answers_dict = {}

        for q in questions:
            total_marks += Decimal(str(q.marks))
            chosen = request.POST.get(f"question_{q.question_id}", "").strip()
            answers_dict[str(q.question_id)] = chosen
            if chosen and chosen.strip().upper() == q.correct_answer.strip().upper():
                earned_score += Decimal(str(q.marks))

        percentage = Decimal("0.00")
        if total_marks > 0:
            percentage = (earned_score / total_marks) * Decimal("100.00")

        passed = bool(percentage >= Decimal(str(quiz.pass_percentage)))

        time_spent = 0
        try:
            time_spent = max(0, int(request.POST.get("time_spent_seconds", "0")))
        except (ValueError, TypeError):
            time_spent = 0

        attempt = QuizAttempt.objects.create(
            quiz=quiz,
            student=student,
            score=earned_score,
            total_marks=total_marks,
            percentage=percentage.quantize(Decimal("0.01")),
            passed=passed,
            answers_json=json.dumps(answers_dict),
            time_spent_seconds=time_spent
        )

        if passed:
            messages.success(
                request,
                f"Congratulations! You scored {percentage:.1f}% and passed '{quiz.title}'."
            )
        else:
            messages.warning(
                request,
                f"You scored {percentage:.1f}%. The passing threshold is {quiz.pass_percentage}%. Review your answers below."
            )

        return redirect("quiz_result", attempt_id=attempt.attempt_id)

    attempts_left = None
    if quiz.max_attempts > 0:
        attempts_left = max(0, quiz.max_attempts - attempt_count)

    context = {
        "quiz": quiz,
        "course": course,
        "questions": questions,
        "student": student,
        "attempt_count": attempt_count,
        "attempts_left": attempts_left,
        "is_enrolled": is_enrolled,
        "is_free_preview": is_free_preview,
    }
    return render(request, "courses/quiz_attempt.html", context)


@login_required
def quiz_result_view(request, attempt_id):
    attempt = get_object_or_404(
        QuizAttempt.objects.select_related("quiz", "quiz__course", "student"),
        attempt_id=attempt_id
    )
    quiz = attempt.quiz
    course = quiz.course

    is_admin = is_admin_user(request.user)
    is_owner = bool(request.user.email and attempt.student.email.lower() == request.user.email.lower())
    is_instructor = False
    instructor = get_instructor_for_user(request.user)
    if instructor and (course.instructor == instructor or course.instructor is None):
        is_instructor = True

    if not (is_admin or is_owner or is_instructor):
        messages.error(request, "You are not authorized to view this quiz result.")
        return redirect("course_detail", course_id=course.course_id)

    try:
        answers_dict = json.loads(attempt.answers_json) if attempt.answers_json else {}
    except Exception:
        answers_dict = {}

    questions = quiz.questions.all().order_by("order", "question_id")
    reviewed_questions = []

    correct_count = 0
    total_questions = questions.count()

    for q in questions:
        chosen = answers_dict.get(str(q.question_id), "")
        is_correct = bool(chosen and chosen.strip().upper() == q.correct_answer.strip().upper())
        if is_correct:
            correct_count += 1

        options = []
        if q.question_type == "multiple_choice":
            if q.option_a: options.append({"code": "A", "text": q.option_a})
            if q.option_b: options.append({"code": "B", "text": q.option_b})
            if q.option_c: options.append({"code": "C", "text": q.option_c})
            if q.option_d: options.append({"code": "D", "text": q.option_d})
        elif q.question_type == "true_false":
            options.append({"code": "True", "text": "True"})
            options.append({"code": "False", "text": "False"})

        reviewed_questions.append({
            "question": q,
            "chosen": chosen,
            "is_correct": is_correct,
            "options": options,
            "correct_answer": q.correct_answer,
            "explanation": q.explanation,
        })

    total_student_attempts = QuizAttempt.objects.filter(quiz=quiz, student=attempt.student).count()
    can_retake = True
    if quiz.max_attempts > 0 and total_student_attempts >= quiz.max_attempts:
        can_retake = False

    time_minutes = attempt.time_spent_seconds // 60
    time_seconds = attempt.time_spent_seconds % 60

    context = {
        "attempt": attempt,
        "quiz": quiz,
        "course": course,
        "reviewed_questions": reviewed_questions,
        "correct_count": correct_count,
        "total_questions": total_questions,
        "can_retake": can_retake,
        "attempts_used": total_student_attempts,
        "time_minutes": time_minutes,
        "time_seconds": time_seconds,
    }
    return render(request, "courses/quiz_result.html", context)


# ---------------------------------------------------------------------------
# Instructor Quiz & Question Management
# ---------------------------------------------------------------------------

@login_required
def instructor_course_quizzes_view(request, course_id):
    course = get_object_or_404(Course, course_id=course_id)
    allowed, instructor = can_manage_course(request.user, course)
    if not allowed:
        messages.error(request, "Unauthorized: You can only view quizzes for your own courses.")
        profile = UserProfile.objects.filter(user=request.user).first()
        if profile and profile.role == "instructor":
            return redirect("instructor_courses")
        return redirect("dashboard")

    quizzes = course.quizzes.all().annotate(
        question_count=Count("questions")
    ).order_by("-created_at")

    total_quizzes = quizzes.count()
    total_questions = sum(q.question_count for q in quizzes)

    context = {
        "course": course,
        "quizzes": quizzes,
        "total_quizzes": total_quizzes,
        "total_questions": total_questions,
        "instructor": course.instructor or instructor,
    }
    return render(request, "instructor/instructor_course_quizzes.html", context)


@login_required
def instructor_quiz_create_view(request, course_id):
    course = get_object_or_404(Course, course_id=course_id)
    allowed, instructor = can_manage_course(request.user, course)
    if not allowed:
        messages.error(request, "Unauthorized: You can only create quizzes for your own courses.")
        return redirect("instructor_courses")

    if request.method == "POST":
        form = QuizForm(request.POST, instructor=instructor)
        if form.is_valid():
            quiz = form.save(commit=False)
            quiz.course = course
            quiz.save()
            messages.success(request, f'Quiz "{quiz.title}" created successfully! Add your questions below.')
            return redirect("instructor_quiz_questions", quiz_id=quiz.quiz_id)
    else:
        form = QuizForm(
            initial={
                "course": course,
                "pass_percentage": 60,
                "time_limit_minutes": 15,
                "max_attempts": 3,
                "is_active": True,
            },
            instructor=instructor,
        )

    context = {
        "form": form,
        "course": course,
        "is_create": True,
    }
    return render(request, "instructor/instructor_quiz_form.html", context)


@login_required
def instructor_quiz_edit_view(request, quiz_id):
    # 1. Fetch existing quiz and preserve its course relationship
    quiz = get_object_or_404(Quiz.objects.select_related("course"), pk=quiz_id)
    course = quiz.course

    # 2. Permission check: verify logged-in user can manage this course
    allowed, instructor = can_manage_course(request.user, course)
    if not allowed and request.session.get("user_email"):
        session_email = request.session.get("user_email").strip().lower()
        if course.instructor and course.instructor.email.strip().lower() == session_email:
            allowed = True
            instructor = course.instructor

    if not allowed:
        messages.error(request, "You do not have permission to edit this quiz.")
        profile = UserProfile.objects.filter(user=request.user).first()
        if profile and profile.role == "instructor":
            return redirect("instructor_courses")
        return redirect("dashboard")

    # 3. Handle POST update
    if request.method == "POST":
        # Form values with support for project field names and aliases
        title = request.POST.get("title", "").strip()
        instructions = (request.POST.get("description") or request.POST.get("instructions") or "").strip()

        passing_threshold = request.POST.get("pass_percentage") or request.POST.get("passing_threshold") or "60"
        time_limit = request.POST.get("time_limit_minutes") or request.POST.get("time_limit") or "0"
        max_attempts = request.POST.get("max_attempts", "0")
        is_active = ("is_active" in request.POST) and (request.POST.get("is_active") in ["on", "true", "True", "1", True])

        form = QuizForm(request.POST, instance=quiz, instructor=instructor)

        # Validation: Title required
        if not title:
            messages.error(request, "Quiz title is required.")
            return render(
                request,
                "instructor/instructor_quiz_form.html",
                {
                    "form": form,
                    "quiz": quiz,
                    "course": course,
                    "is_create": False,
                }
            )

        # Numeric field parsing
        try:
            passing_threshold_int = int(str(passing_threshold).strip())
            time_limit_int = int(str(time_limit).strip())
            max_attempts_int = int(str(max_attempts).strip())
        except (ValueError, TypeError):
            messages.error(
                request,
                "Passing threshold, time limit and max attempts must be valid numbers."
            )
            return render(
                request,
                "instructor/instructor_quiz_form.html",
                {
                    "form": form,
                    "quiz": quiz,
                    "course": course,
                    "is_create": False,
                }
            )

        # Numeric value range checks
        if passing_threshold_int < 0 or passing_threshold_int > 100:
            messages.error(request, "Passing threshold must be between 0 and 100.")
            return render(
                request,
                "instructor/instructor_quiz_form.html",
                {
                    "form": form,
                    "quiz": quiz,
                    "course": course,
                    "is_create": False,
                }
            )

        if time_limit_int < 0:
            messages.error(request, "Time limit cannot be negative.")
            return render(
                request,
                "instructor/instructor_quiz_form.html",
                {
                    "form": form,
                    "quiz": quiz,
                    "course": course,
                    "is_create": False,
                }
            )

        if max_attempts_int < 0:
            messages.error(request, "Maximum attempts cannot be negative.")
            return render(
                request,
                "instructor/instructor_quiz_form.html",
                {
                    "form": form,
                    "quiz": quiz,
                    "course": course,
                    "is_create": False,
                }
            )

        # 4. UPDATE existing Quiz record; strictly preserve course ForeignKey
        quiz.title = title
        quiz.description = instructions
        quiz.pass_percentage = passing_threshold_int
        quiz.time_limit_minutes = time_limit_int
        quiz.max_attempts = max_attempts_int
        quiz.is_active = is_active
        quiz.course = course  # Ensure course relationship remains unchanged
        quiz.save()

        # 5. Success message & Redirect back to edit page
        messages.success(request, "Quiz settings updated successfully!")
        return redirect("instructor_quiz_edit", quiz_id=quiz.quiz_id)

    # -----------------------------
    # GET request
    # -----------------------------
    form = QuizForm(instance=quiz, instructor=instructor)
    return render(
        request,
        "instructor/instructor_quiz_form.html",
        {
            "form": form,
            "quiz": quiz,
            "course": course,
            "is_create": False,
        }
    )

@login_required
def instructor_quiz_delete_view(request, quiz_id):
    quiz = get_object_or_404(Quiz.objects.select_related("course"), quiz_id=quiz_id)
    allowed, _ = can_manage_course(request.user, quiz.course)
    if not allowed:
        messages.error(request, "Unauthorized: You can only delete quizzes for your own courses.")
        return redirect("instructor_courses")

    course_id = quiz.course.course_id
    quiz_title = quiz.title
    quiz.delete()
    messages.success(request, f'Quiz "{quiz_title}" was deleted.')
    return redirect("instructor_course_quizzes", course_id=course_id)


@login_required
def instructor_quiz_questions_view(request, quiz_id):
    quiz = get_object_or_404(Quiz.objects.select_related("course", "course__instructor"), quiz_id=quiz_id)
    course = quiz.course
    allowed, instructor = can_manage_course(request.user, course)
    if not allowed:
        messages.error(request, "Unauthorized: You can only manage questions for your own courses.")
        profile = UserProfile.objects.filter(user=request.user).first()
        if profile and profile.role == "instructor":
            return redirect("instructor_courses")
        return redirect("dashboard")

    questions = quiz.questions.all().order_by("order", "question_id")
    total_questions = questions.count()
    total_marks = quiz.total_marks

    context = {
        "quiz": quiz,
        "course": course,
        "questions": questions,
        "total_questions": total_questions,
        "total_marks": total_marks,
        "instructor": course.instructor or instructor,
    }
    return render(request, "instructor/instructor_quiz_questions.html", context)


@login_required
def instructor_question_create_view(request, quiz_id):
    quiz = get_object_or_404(Quiz.objects.select_related("course"), quiz_id=quiz_id)
    course = quiz.course
    allowed, _ = can_manage_course(request.user, course)
    if not allowed:
        messages.error(request, "Unauthorized: You can only add questions to your own quizzes.")
        return redirect("instructor_courses")

    if request.method == "POST":
        form = QuestionForm(request.POST)
        if form.is_valid():
            question = form.save(commit=False)
            question.quiz = quiz
            question.save()
            messages.success(request, f"Question #{question.order} successfully added.")
            if "save_and_add_another" in request.POST:
                return redirect("instructor_question_create", quiz_id=quiz.quiz_id)
            return redirect("instructor_quiz_questions", quiz_id=quiz.quiz_id)
    else:
        next_order = (quiz.questions.aggregate(Max("order"))["order__max"] or 0) + 1
        form = QuestionForm(initial={"order": next_order, "marks": 1, "question_type": "multiple_choice"})

    context = {
        "form": form,
        "quiz": quiz,
        "course": course,
        "is_create": True,
    }
    return render(request, "instructor/instructor_question_form.html", context)


@login_required
def instructor_question_edit_view(request, question_id):
    question = get_object_or_404(
        Question.objects.select_related("quiz", "quiz__course"),
        question_id=question_id
    )
    quiz = question.quiz
    course = quiz.course
    allowed, _ = can_manage_course(request.user, course)
    if not allowed:
        messages.error(request, "Unauthorized: You can only edit questions for your own courses.")
        return redirect("instructor_courses")

    if request.method == "POST":
        form = QuestionForm(request.POST, instance=question)
        if form.is_valid():
            form.save()
            messages.success(request, f"Question #{question.order} updated successfully.")
            return redirect("instructor_quiz_questions", quiz_id=quiz.quiz_id)
    else:
        form = QuestionForm(instance=question)

    context = {
        "form": form,
        "question": question,
        "quiz": quiz,
        "course": course,
        "is_create": False,
    }
    return render(request, "instructor/instructor_question_form.html", context)


@login_required
def instructor_question_delete_view(request, question_id):
    question = get_object_or_404(
        Question.objects.select_related("quiz", "quiz__course"),
        question_id=question_id
    )
    quiz = question.quiz
    course = quiz.course
    allowed, _ = can_manage_course(request.user, course)
    if not allowed:
        messages.error(request, "Unauthorized: You can only delete questions from your own courses.")
        return redirect("instructor_courses")

    order_num = question.order
    question.delete()
    messages.success(request, f"Question #{order_num} has been deleted.")
    return redirect("instructor_quiz_questions", quiz_id=quiz.quiz_id)


@login_required
def instructor_content_quiz_manage_view(request, content_id):
    content = get_object_or_404(CourseContent.objects.select_related("course"), content_id=content_id)
    allowed, _ = can_manage_course(request.user, content.course)
    if not allowed:
        messages.error(request, "Unauthorized: You can only manage content for your own courses.")
        return redirect("instructor_courses")

    quiz = content.linked_quiz
    if not quiz:
        quiz = Quiz.objects.create(
            course=content.course,
            content=content,
            title=content.title,
            description=content.description or f"Assessment for {content.title}",
            pass_percentage=60,
            time_limit_minutes=15,
            max_attempts=3,
            is_active=True
        )
    return redirect("instructor_quiz_questions", quiz_id=quiz.quiz_id)


@admin_required
def admin_feedbacks_view(request):
    q = request.GET.get("q", "").strip()
    rating_filter = request.GET.get("rating", "all").strip()

    feedbacks_qs = Feedback.objects.select_related("student", "course", "course__instructor").order_by("-created_at")

    if rating_filter.isdigit():
        feedbacks_qs = feedbacks_qs.filter(rating=int(rating_filter))

    if q:
        feedbacks_qs = feedbacks_qs.filter(
            Q(student__first_name__icontains=q) |
            Q(student__last_name__icontains=q) |
            Q(student__email__icontains=q) |
            Q(course__title__icontains=q) |
            Q(comment__icontains=q)
        )

    total_feedbacks = Feedback.objects.count()
    avg_rating_val = Feedback.objects.aggregate(models.Avg("rating"))["rating__avg"]
    avg_rating_display = round(float(avg_rating_val), 1) if avg_rating_val is not None else 0.0

    five_star_count = Feedback.objects.filter(rating=5).count()
    four_star_count = Feedback.objects.filter(rating=4).count()

    context = {
        "feedbacks": feedbacks_qs,
        "total_feedbacks": total_feedbacks,
        "avg_rating_display": avg_rating_display,
        "five_star_count": five_star_count,
        "four_star_count": four_star_count,
        "q": q,
        "rating_filter": rating_filter,
        "active_tab": "feedbacks",
    }
    return render(request, "admin_feedbacks.html", context)


@admin_required
def admin_feedback_delete_view(request, feedback_id):
    if request.method == "POST":
        feedback_obj = get_object_or_404(Feedback, feedback_id=feedback_id)
        course_title = feedback_obj.course.title
        student_name = feedback_obj.student.full_name
        feedback_obj.delete()
        messages.success(request, f"Feedback from {student_name} on '{course_title}' was successfully removed.")
    return redirect("admin_feedbacks")

@login_required
def feedback_reply_view(request, feedback_id):
    if request.method != "POST":
        return redirect("admin_feedbacks")

    feedback_obj = get_object_or_404(Feedback, feedback_id=feedback_id)

    user = request.user
    is_admin = user.is_staff or user.is_superuser
    profile = UserProfile.objects.filter(user=user).first()
    if profile and profile.role == "admin":
        is_admin = True

    is_instructor = False
    instructor = get_instructor_for_user(user)
    if instructor and (feedback_obj.course.instructor == instructor or feedback_obj.course.instructor is None):
        is_instructor = True

    if not is_admin and not is_instructor:
        messages.error(request, "You do not have permission to reply to this feedback.")
        return redirect("course_detail", course_id=feedback_obj.course.course_id)

    reply_text = request.POST.get("reply_text", "").strip()
    action = request.POST.get("action", "save")

    if action == "delete":
        feedback_obj.reply_text = ""
        feedback_obj.replied_at = None
        feedback_obj.replied_by = None
        feedback_obj.save(update_fields=["reply_text", "replied_at", "replied_by"])
        messages.success(request, f"Reply to {feedback_obj.student.full_name}'s feedback was removed.")
    elif not reply_text:
        messages.error(request, "Reply text cannot be empty.")
    else:
        feedback_obj.reply_text = reply_text
        feedback_obj.replied_at = timezone.now()
        feedback_obj.replied_by = user
        feedback_obj.save(update_fields=["reply_text", "replied_at", "replied_by"])
        create_user_notification(
            feedback_obj.student,
            f"New Reply on {feedback_obj.course.title}",
            f"An instructor or administrator replied to your course review: \"{reply_text[:120]}\"",
            link=reverse("course_detail", args=[feedback_obj.course.course_id]),
        )
        messages.success(request, f"Reply successfully posted to {feedback_obj.student.full_name}'s review!")

    redirect_target = request.POST.get("next") or request.META.get("HTTP_REFERER") or "admin_feedbacks"
    return redirect(redirect_target)


@login_required
def course_completion_view(request, course_id):
    course = get_object_or_404(Course, course_id=course_id)
    student = get_student_for_user(request.user)

    is_course_manager = False
    if request.user.is_staff or request.user.is_superuser:
        is_course_manager = True
    else:
        profile = UserProfile.objects.filter(user=request.user).first()
        if profile and profile.role == "admin":
            is_course_manager = True
        elif profile and profile.role == "instructor":
            inst = get_instructor_for_user(request.user)
            if inst and (course.instructor == inst or course.instructor is None):
                is_course_manager = True

    enrollment = None
    if student:
        enrollment = Enrollment.objects.filter(student=student, course=course).first()

    if not enrollment and not is_course_manager:
        messages.error(request, "You must be enrolled in this course to access the Certificate of Completion.")
        return redirect("course_detail", course_id=course_id)

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "mark_complete" and enrollment and enrollment.status == "active":
            enrollment.status = "completed"
            enrollment.save(update_fields=["status"])
            try:
                send_course_completion_email(enrollment.student, enrollment.course)
            except Exception as e:
                pass
            create_user_notification(
                request.user,
                f"Course Completed: {course.title}",
                f"Congratulations! You completed {course.title}. Your Certificate of Completion is now available.",
                link=reverse("course_completion", args=[course.course_id]),
            )
            messages.success(request, f"Congratulations! You have completed '{course.title}'.")
            return redirect("course_completion", course_id=course_id)
        elif action == "submit_feedback":
            if not student or not enrollment:
                messages.error(request, "You must be enrolled in this course to give feedback.")
                return redirect("course_completion", course_id=course_id)
            rating_val = request.POST.get("rating")
            comment_val = request.POST.get("comment", "").strip()
            try:
                r_int = int(rating_val)
                if r_int < 1 or r_int > 5:
                    raise ValueError
                try:
                    fb_obj, crt = Feedback.objects.update_or_create(
                        student=student,
                        course=course,
                        defaults={"rating": r_int, "comment": comment_val}
                    )
                except IntegrityError:
                    fb_obj = Feedback.objects.filter(student=student, course=course).first()
                    if fb_obj:
                        fb_obj.rating = r_int
                        fb_obj.comment = comment_val
                        fb_obj.save(update_fields=["rating", "comment", "updated_at"])
                        crt = False
                act_msg = "submitted" if crt else "updated"
                messages.success(request, f"Thank you! Your feedback has been {act_msg} successfully.")
            except (TypeError, ValueError):
                messages.error(request, "Please provide a valid rating between 1 and 5 stars.")
            return redirect("course_completion", course_id=course_id)

    display_student = student
    if not display_student:
        first_comp = Enrollment.objects.filter(course=course, status="completed").first()
        if first_comp:
            display_student = first_comp.student
            enrollment = first_comp
        else:
            display_student = Student(first_name=request.user.first_name or "Learner", last_name=request.user.last_name or "")

    std_id = getattr(display_student, 'student_id', None) or 1
    enr_id = getattr(enrollment, 'enrollment_id', None) or 1
    cert_id = f"EDU-{course.course_id:04d}-{int(std_id):04d}-{int(enr_id):04d}"
    completion_date = getattr(enrollment, 'enrollment_date', timezone.now())

    contents_count = course.contents.count()
    quizzes_count = course.quizzes.filter(is_active=True).count()

    user_feedback = None
    if student:
        user_feedback = Feedback.objects.filter(student=student, course=course).first()
    feedback_form = FeedbackForm(instance=user_feedback)

    context = {
        "course": course,
        "student": display_student,
        "enrollment": enrollment,
        "cert_id": cert_id,
        "completion_date": completion_date,
        "contents_count": contents_count,
        "quizzes_count": quizzes_count,
        "user_feedback": user_feedback,
        "feedback_form": feedback_form,
    }
    return render(request, "course_completion.html", context)


@login_required
def notifications_list_view(request):
    if request.method == "POST" and is_admin_user(request.user):
        title = request.POST.get("title", "").strip()
        message = request.POST.get("message", "").strip()
        target_user_id = request.POST.get("target_user", "").strip()
        if not title or not message:
            messages.error(request, "Notification title and message are required.")
        else:
            target_user = None
            if target_user_id:
                target_user = User.objects.filter(id=target_user_id).first()
            Notification.objects.create(
                user=target_user,
                title=title[:200],
                message=message,
            )
            messages.success(request, "Notification created successfully.")
            return redirect("notifications_list")

    notifications_qs = Notification.objects.filter(
        Q(user=request.user) | Q(user__isnull=True)
    ).order_by("-timestamp", "-notification_id")
    unread_count = notifications_qs.filter(is_read=False).count()
    users_for_admin = User.objects.filter(is_active=True).order_by("username") if is_admin_user(request.user) else None

    return render(
        request,
        "notifications.html",
        {
            "notifications": notifications_qs,
            "unread_count": unread_count,
            "is_admin": is_admin_user(request.user),
            "users_for_admin": users_for_admin,
        },
    )


@login_required
def notification_mark_read_view(request, notification_id):
    if request.method == "POST":
        notif = get_object_or_404(
            Notification,
            Q(user=request.user) | Q(user__isnull=True),
            notification_id=notification_id,
        )
        if not notif.is_read:
            notif.is_read = True
            notif.save(update_fields=["is_read"])
            messages.success(request, "Notification marked as read.")
    return redirect(request.POST.get("next") or "notifications_list")


@login_required
def notifications_mark_all_read_view(request):
    if request.method == "POST":
        Notification.objects.filter(
            Q(user=request.user) | Q(user__isnull=True),
            is_read=False,
        ).update(is_read=True)
        messages.success(request, "All notifications marked as read.")
    return redirect(request.POST.get("next") or "notifications_list")


@admin_required
def admin_notifications_view(request):
    if request.method == "POST":
        form = AdminNotificationForm(request.POST)
        if form.is_valid():
            audience = form.cleaned_data["audience"]
            title = form.cleaned_data["title"]
            message = form.cleaned_data["message"]
            link = form.cleaned_data.get("link", "")
            target_user = form.cleaned_data.get("target_user")

            if audience == "all":
                Notification.objects.create(
                    user=None,
                    title=title,
                    message=message,
                    link=link,
                )
                messages.success(request, "Platform broadcast notification sent to all users.")
            elif audience == "specific":
                Notification.objects.create(
                    user=target_user,
                    title=title,
                    message=message,
                    link=link,
                )
                messages.success(request, f"Notification sent to {target_user.username}.")
            else:
                target_role = "student" if audience == "students" else "instructor"
                recipient_ids = list(
                    UserProfile.objects.filter(
                        role=target_role,
                        user__is_active=True,
                    ).values_list("user_id", flat=True).distinct()
                )
                if not recipient_ids:
                    messages.warning(request, f"No active {target_role} accounts were found to notify.")
                    return redirect("admin_notifications")
                Notification.objects.bulk_create([
                    Notification(user_id=uid, title=title, message=message, link=link)
                    for uid in recipient_ids
                ])
                label = "student" if target_role == "student" else "instructor"
                suffix = "" if len(recipient_ids) == 1 else "s"
                messages.success(request, f"Notification sent to {len(recipient_ids)} active {label}{suffix}.")
            return redirect("admin_notifications")
        else:
            messages.error(request, "Please review the notification form errors below.")
    else:
        form = AdminNotificationForm()

    q = request.GET.get("q", "").strip()
    scope_filter = request.GET.get("scope", "all").strip()
    status_filter = request.GET.get("status", "all").strip()

    notifs_qs = Notification.objects.select_related("user").order_by("-timestamp", "-notification_id")
    if q:
        notifs_qs = notifs_qs.filter(
            Q(title__icontains=q) |
            Q(message__icontains=q) |
            Q(user__username__icontains=q) |
            Q(user__email__icontains=q)
        )
    if scope_filter == "broadcast":
        notifs_qs = notifs_qs.filter(user__isnull=True)
    elif scope_filter == "targeted":
        notifs_qs = notifs_qs.filter(user__isnull=False)

    if status_filter == "unread":
        notifs_qs = notifs_qs.filter(is_read=False)
    elif status_filter == "read":
        notifs_qs = notifs_qs.filter(is_read=True)

    all_notifs = Notification.objects.all()
    context = {
        "form": form,
        "notifications": notifs_qs[:100],
        "total_notifications": all_notifs.count(),
        "broadcast_count": all_notifs.filter(user__isnull=True).count(),
        "unread_count": all_notifs.filter(is_read=False).count(),
        "read_count": all_notifs.filter(is_read=True).count(),
        "q": q,
        "scope_filter": scope_filter,
        "status_filter": status_filter,
        "active_tab": "notifications",
    }
    return render(request, "admin_notifications.html", context)


@admin_required
def admin_notification_delete_view(request, notification_id):
    if request.method == "POST":
        notif = get_object_or_404(Notification, notification_id=notification_id)
        title = notif.title
        notif.delete()
        messages.success(request, f'Notification "{title}" deleted.')
    return redirect("admin_notifications")
