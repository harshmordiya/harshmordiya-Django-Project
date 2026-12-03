from django.core.exceptions import ValidationError
from decimal import Decimal
from django.db import models
from django.utils import timezone
from django.db.models.signals import pre_delete
from django.dispatch import receiver
from django.core.validators import MinValueValidator, MaxValueValidator


class Admin(models.Model):
    admin_id = models.AutoField(primary_key=True)
    first_name = models.CharField(max_length=100)
    last_name = models.CharField(max_length=100)
    email = models.EmailField(unique=True)
    phone = models.CharField(max_length=15)
    password = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.first_name} {self.last_name}"


class Student(models.Model):
    student_id = models.AutoField(primary_key=True)
    first_name = models.CharField(max_length=100)
    last_name = models.CharField(max_length=100, blank=True, default="")
    email = models.EmailField(unique=True)
    date_of_birth = models.DateField(null=True, blank=True)
    phone = models.CharField(max_length=15, blank=True, default="")
    address = models.TextField(blank=True, default="")
    bio = models.TextField(blank=True, default="", help_text="Short biography or learning goals")
    profile_picture = models.ImageField(
        upload_to="profile_pics/",
        blank=True,
        null=True,
        help_text="Upload student profile picture"
    )
    enrollment_date = models.DateTimeField(default=timezone.now, null=True, blank=True)

    class Meta:
        ordering = ["-student_id"]
        verbose_name = "Student"
        verbose_name_plural = "Students"

    def __str__(self):
        full = f"{self.first_name} {self.last_name}".strip()
        return full if full else self.email

    @property
    def full_name(self):
        full = f"{self.first_name} {self.last_name}".strip()
        return full if full else self.email

    @property
    def profile_picture_url(self):
        if self.profile_picture:
            try:
                return self.profile_picture.url
            except Exception:
                return None
        return None

    @property
    def user(self):
        from django.contrib.auth.models import User
        return User.objects.filter(email__iexact=self.email).first()

    @property
    def enrolled_courses_count(self):
        if "enrolled_courses_count" in self.__dict__:
            return self.__dict__["enrolled_courses_count"]
        return self.enrollments.filter(status__in=["active", "completed"]).count()

    @enrolled_courses_count.setter
    def enrolled_courses_count(self, value):
        self.__dict__["enrolled_courses_count"] = value

    @property
    def enrollments_count(self):
        if "enrollments_count" in self.__dict__:
            return self.__dict__["enrollments_count"]
        return self.enrolled_courses_count

    @enrollments_count.setter
    def enrollments_count(self, value):
        self.__dict__["enrollments_count"] = value

    @property
    def total_paid_amount(self):
        if "total_paid_amount" in self.__dict__:
            return self.__dict__["total_paid_amount"]
        total = self.payments.filter(
            status__in=["paid", "verified", "captured", "success", "completed"]
        ).aggregate(models.Sum("amount"))["amount__sum"]
        return total or Decimal("0.00")

    @total_paid_amount.setter
    def total_paid_amount(self, value):
        self.__dict__["total_paid_amount"] = value

    @property
    def paid_total(self):
        if "paid_total" in self.__dict__:
            return self.__dict__["paid_total"]
        return self.total_paid_amount

    @paid_total.setter
    def paid_total(self, value):
        self.__dict__["paid_total"] = value

    @property
    def quiz_attempts_count(self):
        return self.quiz_attempts.count()

    @property
    def passed_quiz_attempts_count(self):
        return self.quiz_attempts.filter(passed=True).count()

    @property
    def average_quiz_score(self):
        attempts = self.quiz_attempts.all()
        if not attempts.exists():
            return Decimal("0.00")
        avg = attempts.aggregate(models.Avg("percentage"))["percentage__avg"]
        return round(Decimal(str(avg)), 1) if avg is not None else Decimal("0.00")

class Feedback(models.Model):
    feedback_id = models.AutoField(primary_key=True)

    student = models.ForeignKey(
        'Student',
        on_delete=models.CASCADE,
        related_name='feedbacks'
    )

    course = models.ForeignKey(
        'Course',
        on_delete=models.CASCADE,
        related_name='feedbacks'
    )

    rating = models.PositiveSmallIntegerField(
        validators=[
            MinValueValidator(1),
            MaxValueValidator(5)
        ]
    )

    comment = models.TextField(blank=True, null=True)
    reply_text = models.TextField(blank=True, default="", help_text="Admin or Instructor reply to feedback")
    replied_at = models.DateTimeField(null=True, blank=True)
    replied_by = models.ForeignKey(
        'auth.User',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="feedback_replies"
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        unique_together = ('student', 'course')
        constraints = [
            models.UniqueConstraint(
                fields=['student', 'course'],
                name='unique_feedback_per_student_course'
            )
        ]

    def clean(self):
        super().clean()
        if self.rating is not None and (self.rating < 1 or self.rating > 5):
            raise ValidationError({'rating': "Rating must be between 1 and 5 stars."})
        # Prevent duplicate feedback from the same student for the same course
        if self.student_id and self.course_id:
            duplicate_qs = Feedback.objects.filter(student_id=self.student_id, course_id=self.course_id)
            if self.pk:
                duplicate_qs = duplicate_qs.exclude(pk=self.pk)
            if duplicate_qs.exists():
                raise ValidationError("You have already submitted feedback for this course. Duplicate feedback is not permitted.")

    def __str__(self):
        return f"{self.student} - {self.course} ({self.rating}/5)"

    @property
    def is_replied(self):
        return bool(self.reply_text and self.reply_text.strip())

class Instructor(models.Model):
    instructor_id = models.AutoField(primary_key=True)
    first_name = models.CharField(max_length=100)
    last_name = models.CharField(max_length=100, blank=True, default="")
    email = models.EmailField(unique=True)
    phone = models.CharField(max_length=15, blank=True, default="")
    specialization = models.CharField(max_length=150, blank=True, default="General")
    hire_date = models.DateTimeField(auto_now_add=True)
    bio = models.TextField(blank=True, default="", help_text="Short biography or teaching background")
    profile_picture = models.ImageField(
        upload_to="profile_pics/",
        blank=True,
        null=True,
        help_text="Upload instructor profile picture"
    )

    class Meta:
        ordering = ["-instructor_id"]
        verbose_name = "Instructor"
        verbose_name_plural = "Instructors"

    def __str__(self):
        full = f"{self.first_name} {self.last_name}".strip()
        return full if full else self.email

    @property
    def full_name(self):
        full = f"{self.first_name} {self.last_name}".strip()
        return full if full else self.email

    @property
    def courses(self):
        return self.course_set.all()

    @property
    def courses_count(self):
        if "courses_count" in self.__dict__:
            return self.__dict__["courses_count"]
        return self.course_set.count()

    @courses_count.setter
    def courses_count(self, value):
        self.__dict__["courses_count"] = value

    @property
    def students_count(self):
        if "students_count" in self.__dict__:
            return self.__dict__["students_count"]
        return self.course_set.filter(
            enrollments__status__in=["active", "completed"]
        ).values("enrollments__student").distinct().count()

    @students_count.setter
    def students_count(self, value):
        self.__dict__["students_count"] = value


class UserProfile(models.Model):
    ROLE_CHOICES = [
        ("admin", "Admin"),
        ("student", "Student"),
        ("instructor", "Instructor"),
    ]

    user = models.OneToOneField(
        "auth.User",
        on_delete=models.CASCADE
    )

    role = models.CharField(
        max_length=20,
        choices=ROLE_CHOICES
    )

    def __str__(self):
        return f"{self.user.username} - {self.role}"


class PasswordResetOTP(models.Model):
    user = models.ForeignKey(
        "auth.User",
        on_delete=models.CASCADE
    )

    otp = models.CharField(max_length=6)

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    is_verified = models.BooleanField(
        default=False
    )

    def __str__(self):
        return f"{self.user.username} - {self.otp}"


class Course(models.Model):
    CATEGORY_CHOICES = [
        ("programming", "Programming"),
        ("web_development", "Web Development"),
        ("data_science", "Data Science"),
        ("design", "Design"),
        ("business", "Business"),
        ("other", "Other"),
    ]

    course_id = models.AutoField(primary_key=True)

    title = models.CharField(
        max_length=200
    )

    category = models.CharField(
        max_length=50,
        choices=CATEGORY_CHOICES
    )

    price = models.DecimalField(
        max_digits=10,
        decimal_places=2
    )

    description = models.TextField()

    duration = models.CharField(
        max_length=100
    )

    instructor = models.ForeignKey(
        "Instructor",
        on_delete=models.SET_NULL,
        null=True,
        blank=True
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    updated_at = models.DateTimeField(
        auto_now=True
    )

    is_active = models.BooleanField(
        default=True
    )

    def __str__(self):
        return self.title

    @property
    def enrolled_students_count(self):
        if "enrolled_students_count" in self.__dict__:
            return self.__dict__["enrolled_students_count"]
        return self.enrollments.filter(status__in=["active", "completed"]).count()

    @enrolled_students_count.setter
    def enrolled_students_count(self, value):
        self.__dict__["enrolled_students_count"] = value

    @property
    def enrolled_count(self):
        if "enrolled_count" in self.__dict__:
            return self.__dict__["enrolled_count"]
        return self.enrolled_students_count

    @enrolled_count.setter
    def enrolled_count(self, value):
        self.__dict__["enrolled_count"] = value

    @property
    def quizzes_count(self):
        if "quizzes_count" in self.__dict__:
            return self.__dict__["quizzes_count"]
        return self.contents.filter(content_type="quiz").count()

    @quizzes_count.setter
    def quizzes_count(self, value):
        self.__dict__["quizzes_count"] = value

    @property
    def contents_count(self):
        if "contents_count" in self.__dict__:
            return self.__dict__["contents_count"]
        return self.contents.count()

    @contents_count.setter
    def contents_count(self, value):
        self.__dict__["contents_count"] = value

    @property
    def average_rating(self):
        feedbacks = self.feedbacks.all()
        if not feedbacks.exists():
            return 0.0
        avg = feedbacks.aggregate(models.Avg("rating"))["rating__avg"]
        return round(float(avg), 1) if avg is not None else 0.0

    @property
    def feedback_count(self):
        return self.feedbacks.count()

    @property
    def cover_image_static(self):
        """Return static cover image path matched by course topic keywords or category."""
        text = f"{self.title or ''} {self.description or ''}".lower()
        topic_map = (
            (("django", "backend", "server", "api", "rest"), "core/images/courses/django.jpg"),
            (("marketing", "seo", "campaign", "social media"), "core/images/courses/marketing.jpg"),
            (("graphic design", "illustrator", "photoshop", "typography"), "core/images/courses/graphic_design.jpg"),
            (("communication", "speaking", "presentation"), "core/images/courses/other.jpg"),
        )
        for keywords, image_path in topic_map:
            if any(kw in text for kw in keywords):
                return image_path

        category_map = {
            "programming": "core/images/courses/programming.jpg",
            "web_development": "core/images/courses/web_development.jpg",
            "data_science": "core/images/courses/data_science.jpg",
            "design": "core/images/courses/design.jpg",
            "business": "core/images/courses/business.jpg",
            "other": "core/images/courses/other.jpg",
        }
        return category_map.get(self.category, "core/images/courses/other.jpg")


class Enrollment(models.Model):
    enrollment_id = models.AutoField(primary_key=True)

    student = models.ForeignKey(
        Student,
        on_delete=models.CASCADE,
        related_name="enrollments"
    )

    course = models.ForeignKey(
        Course,
        on_delete=models.CASCADE,
        related_name="enrollments"
    )

    enrollment_date = models.DateTimeField(
        auto_now_add=True
    )

    STATUS_CHOICES = [
        ("active", "Active"),
        ("completed", "Completed"),
        ("cancelled", "Cancelled"),
    ]

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="active"
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["student", "course"],
                name="unique_student_course_enrollment"
            )
        ]

    def __str__(self):
        return f"{self.student} - {self.course} ({self.status})"
    
class Cart(models.Model):
    cart_id = models.AutoField(
        primary_key=True
    )

    student = models.ForeignKey(
        Student,
        on_delete=models.CASCADE,
        related_name="cart_items"
    )

    course = models.ForeignKey(
        Course,
        on_delete=models.CASCADE,
        related_name="cart_items"
    )

    added_at = models.DateTimeField(
        auto_now_add=True
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["student", "course"],
                name="unique_student_course_cart"
            )
        ]

    def __str__(self):
        return f"{self.student} - {self.course}"


class Payment(models.Model):
    payment_id = models.AutoField(
        primary_key=True
    )

    student = models.ForeignKey(
        Student,
        on_delete=models.CASCADE,
        related_name="payments"
    )

    razorpay_order_id = models.CharField(
        max_length=100,
        unique=True
    )

    razorpay_payment_id = models.CharField(
        max_length=100,
        blank=True,
        null=True
    )

    razorpay_signature = models.CharField(
        max_length=255,
        blank=True,
        null=True
    )

    amount = models.DecimalField(
        max_digits=10,
        decimal_places=2
    )

    status = models.CharField(
        max_length=30,
        default="created"
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    def __str__(self):
        return f"{self.student} - {self.razorpay_order_id}"


class CourseContent(models.Model):
    CONTENT_TYPE_CHOICES = [
        ("video", "Video Lesson"),
        ("document", "Document / PDF"),
        ("article", "Reading / Article"),
        ("quiz", "Quiz / Exercise"),
        ("assignment", "Assignment"),
        ("other", "Other"),
    ]

    content_id = models.AutoField(
        primary_key=True
    )
    
    course = models.ForeignKey(
        Course,
        on_delete=models.CASCADE,
        related_name="contents"
    )

    title = models.CharField(
        max_length=200
    )

    description = models.TextField(
        blank=True,
        null=True
    )

    content_type = models.CharField(
        max_length=30,
        choices=CONTENT_TYPE_CHOICES,
        default="video"
    )

    video_url = models.URLField(
        max_length=500,
        blank=True,
        null=True,
        help_text="Link to lecture video (YouTube, Vimeo, or external stream)"
    )

    notes_file = models.FileField(
        upload_to="course_notes/",
        blank=True,
        null=True,
        help_text="Upload notes document directly (PDF, DOCX, TXT, PPT, etc.)"
    )

    file_url = models.URLField(
        max_length=500,
        blank=True,
        null=True,
        help_text="Link to external study material, PDF, or resource"
    )

    text_content = models.TextField(
        blank=True,
        null=True,
        help_text="Lesson notes, article text, or lecture transcript"
    )

    order = models.PositiveIntegerField(
        default=1,
        help_text="Display order in course syllabus"
    )

    duration = models.CharField(
        max_length=50,
        blank=True,
        null=True,
        help_text="Estimated duration (e.g. 15 mins)"
    )

    is_free_preview = models.BooleanField(
        default=False,
        help_text="Whether this content is visible before purchasing"
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    updated_at = models.DateTimeField(
        auto_now=True
    )

    class Meta:
        ordering = ["order", "content_id"]
        verbose_name = "Course Content"
        verbose_name_plural = "Course Contents"

    def __str__(self):
        return f"{self.course.title} - {self.title}"

    @property
    def linked_quiz(self):
        if hasattr(self, "linked_quizzes"):
            direct = self.linked_quizzes.filter(is_active=True).first()
            if direct:
                return direct
        from .models import Quiz
        matching = Quiz.objects.filter(course=self.course, title__iexact=self.title, is_active=True).first()
        if matching:
            return matching
        return Quiz.objects.filter(course=self.course, is_active=True).first()


class InstructorMessage(models.Model):
    message_id = models.AutoField(primary_key=True)
    instructor = models.ForeignKey(
        Instructor,
        on_delete=models.CASCADE,
        related_name="messages"
    )
    course = models.ForeignKey(
        "Course",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="instructor_inquiries",
        help_text="Optional course this inquiry is regarding"
    )
    sender_user = models.ForeignKey(
        "auth.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="sent_instructor_messages",
        help_text="Registered user who sent the message, if authenticated"
    )
    sender_name = models.CharField(max_length=150, help_text="Name of the person contacting the instructor")
    sender_email = models.EmailField(help_text="Email address to reply to")
    subject = models.CharField(max_length=200)
    message = models.TextField()
    reply_text = models.TextField(blank=True, default="", help_text="Instructor response to this inquiry")
    replied_at = models.DateTimeField(null=True, blank=True)
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Instructor Message"
        verbose_name_plural = "Instructor Messages"

    def __str__(self):
        return f"Message from {self.sender_name} to {self.instructor.full_name}: {self.subject}"

    @property
    def is_replied(self):
        return bool(self.reply_text and self.reply_text.strip())


class Quiz(models.Model):
    quiz_id = models.AutoField(primary_key=True)
    course = models.ForeignKey(
        Course,
        on_delete=models.CASCADE,
        related_name="quizzes",
        help_text="Course to which this quiz belongs"
    )
    content = models.ForeignKey(
        "CourseContent",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="linked_quizzes",
        help_text="Associated curriculum lesson item if part of syllabus"
    )
    title = models.CharField(
        max_length=200,
        help_text="Title or topic of the quiz"
    )
    description = models.TextField(
        blank=True,
        default="",
        help_text="Instructions or overview for learners taking this quiz"
    )
    pass_percentage = models.PositiveIntegerField(
        default=60,
        help_text="Minimum score percentage required to pass"
    )
    time_limit_minutes = models.PositiveIntegerField(
        default=15,
        help_text="Time limit in minutes (0 means no time limit)"
    )
    max_attempts = models.PositiveIntegerField(
        default=3,
        help_text="Maximum allowed attempts per student (0 for unlimited)"
    )
    is_active = models.BooleanField(
        default=True,
        help_text="Whether this quiz is active and visible to enrolled students"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Quiz"
        verbose_name_plural = "Quizzes"

    def __str__(self):
        return f"{self.course.title} - {self.title}"

    @property
    def total_questions(self):
        return self.questions.count()

    @property
    def total_marks(self):
        total = self.questions.aggregate(models.Sum("marks"))["marks__sum"]
        return total or 0


class Question(models.Model):
    QUESTION_TYPE_CHOICES = [
        ("multiple_choice", "Multiple Choice"),
        ("true_false", "True / False"),
        ("short_answer", "Short Answer"),
    ]

    question_id = models.AutoField(primary_key=True)
    quiz = models.ForeignKey(
        Quiz,
        on_delete=models.CASCADE,
        related_name="questions",
        help_text="Quiz to which this question belongs"
    )
    question_text = models.TextField(
        help_text="Question prompt or problem statement"
    )
    question_type = models.CharField(
        max_length=20,
        choices=QUESTION_TYPE_CHOICES,
        default="multiple_choice"
    )
    option_a = models.CharField(
        max_length=300,
        blank=True,
        default="",
        help_text="Choice A"
    )
    option_b = models.CharField(
        max_length=300,
        blank=True,
        default="",
        help_text="Choice B"
    )
    option_c = models.CharField(
        max_length=300,
        blank=True,
        default="",
        help_text="Choice C"
    )
    option_d = models.CharField(
        max_length=300,
        blank=True,
        default="",
        help_text="Choice D"
    )
    correct_answer = models.CharField(
        max_length=50,
        help_text="Correct answer code (e.g. A, B, C, D, True, False, or text)"
    )
    explanation = models.TextField(
        blank=True,
        default="",
        help_text="Optional explanation or reference for the correct answer"
    )
    marks = models.PositiveIntegerField(
        default=1,
        help_text="Marks / points awarded for answering this question correctly"
    )
    order = models.PositiveIntegerField(
        default=1,
        help_text="Display order sequence within the quiz"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["order", "question_id"]
        verbose_name = "Question"
        verbose_name_plural = "Questions"

    def __str__(self):
        snippet = (self.question_text[:45] + "...") if len(self.question_text) > 45 else self.question_text
        return f"Q{self.order}: {snippet}"

    @property
    def course(self):
        return self.quiz.course


class QuizAttempt(models.Model):
    attempt_id = models.AutoField(primary_key=True)
    quiz = models.ForeignKey(
        Quiz,
        on_delete=models.CASCADE,
        related_name="attempts",
        help_text="The quiz that was attempted"
    )
    student = models.ForeignKey(
        Student,
        on_delete=models.CASCADE,
        related_name="quiz_attempts",
        help_text="Student who took the quiz"
    )
    score = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("0.00"),
        help_text="Points earned by the student"
    )
    total_marks = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("0.00"),
        help_text="Total possible points"
    )
    percentage = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("0.00"),
        help_text="Score percentage"
    )
    passed = models.BooleanField(
        default=False,
        help_text="Whether the student passed the quiz"
    )
    answers_json = models.TextField(
        blank=True,
        default="{}",
        help_text="JSON mapping of question_id to student chosen answer"
    )
    time_spent_seconds = models.PositiveIntegerField(
        default=0,
        help_text="Time taken in seconds"
    )
    completed_at = models.DateTimeField(
        default=timezone.now
    )

    class Meta:
        ordering = ["-completed_at"]
        verbose_name = "Quiz Attempt"
        verbose_name_plural = "Quiz Attempts"

    def __str__(self):
        return f"{self.student.full_name} - {self.quiz.title} ({self.percentage}%)"

    @property
    def formatted_time_spent(self):
        secs = self.time_spent_seconds or 0
        minutes = secs // 60
        remaining_secs = secs % 60
        if minutes > 0:
            return f"{minutes}m {remaining_secs}s"
        return f"{remaining_secs}s"


class Notification(models.Model):
    notification_id = models.AutoField(primary_key=True)
    user = models.ForeignKey(
        "auth.User",
        on_delete=models.CASCADE,
        related_name="notifications",
        null=True,
        blank=True,
        help_text="Target user for this notification (leave blank for all users)",
    )
    title = models.CharField(max_length=200)
    message = models.TextField()
    timestamp = models.DateTimeField(auto_now_add=True)
    is_read = models.BooleanField(default=False)
    link = models.CharField(
        max_length=255,
        blank=True,
        default="",
        help_text="Optional destination URL associated with this notification",
    )

    class Meta:
        ordering = ["-timestamp", "-notification_id"]
        verbose_name = "Notification"
        verbose_name_plural = "Notifications"

    def __str__(self):
        ts = self.timestamp.strftime("%Y-%m-%d %H:%M") if self.timestamp else "pending"
        return f"{self.title} ({ts})"


@receiver(pre_delete, sender=Instructor)
def deactivate_instructor_courses(sender, instance, **kwargs):
    Course.objects.filter(
        instructor=instance
    ).update(
        is_active=False
    )