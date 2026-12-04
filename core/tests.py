from unittest.mock import patch, MagicMock
from django.test import TestCase, Client
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core import mail
from django.utils import timezone
from django.urls import reverse
from decimal import Decimal

from core.models import Course, CourseContent, Instructor, UserProfile, Student, Enrollment, Payment, InstructorMessage, Cart, Quiz, Question, QuizAttempt, Feedback, Notification
from core.forms import CourseContentForm, QuizForm, QuestionForm


class CourseContentManagementTests(TestCase):
    def setUp(self):
        self.client = Client()

        # Create instructor user and profile
        self.instructor_user = User.objects.create_user(
            username="testinstructor",
            email="instructor@example.com",
            password="testpassword123"
        )
        self.instructor_profile = UserProfile.objects.create(
            user=self.instructor_user,
            role="instructor"
        )
        self.instructor = Instructor.objects.create(
            first_name="Test",
            last_name="Instructor",
            email="instructor@example.com",
            phone="1234567890",
            specialization="Computer Science"
        )

        # Create another student user
        self.student_user = User.objects.create_user(
            username="teststudent",
            email="student@example.com",
            password="testpassword123"
        )
        self.student_profile = UserProfile.objects.create(
            user=self.student_user,
            role="student"
        )

        # Create test course
        self.course = Course.objects.create(
            title="Bootstrap Mastery",
            category="programming",
            price=Decimal("499.00"),
            description="Complete Bootstrap 5 frontend course",
            duration="10 hours",
            instructor=self.instructor,
            is_active=True
        )

        # Create 2 initial lessons
        self.lesson1 = CourseContent.objects.create(
            course=self.course,
            title="Lesson 1: Introduction to Bootstrap",
            content_type="video",
            order=1,
            duration="15 mins",
            is_free_preview=True,
            video_url="https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        )
        self.lesson2 = CourseContent.objects.create(
            course=self.course,
            title="Lesson 2: Grid and Flexbox",
            content_type="document",
            order=2,
            duration="20 mins",
            is_free_preview=False
        )

    def test_form_widgets_have_bootstrap_classes(self):
        """Verify CourseContentForm fields have proper Bootstrap 5 classes."""
        form = CourseContentForm()
        self.assertIn("form-control", form.fields["title"].widget.attrs["class"])
        self.assertIn("form-select", form.fields["content_type"].widget.attrs["class"])
        self.assertIn("form-control", form.fields["order"].widget.attrs["class"])
        self.assertIn("form-control", form.fields["duration"].widget.attrs["class"])
        self.assertIn("form-check-input", form.fields["is_free_preview"].widget.attrs["class"])
        self.assertIn("form-control", form.fields["video_url"].widget.attrs["class"])
        self.assertIn("form-control", form.fields["notes_file"].widget.attrs["class"])
        self.assertIn("form-control", form.fields["file_url"].widget.attrs["class"])
        self.assertIn("form-control", form.fields["description"].widget.attrs["class"])
        self.assertIn("form-control", form.fields["text_content"].widget.attrs["class"])

    def test_unauthorized_user_cannot_access_curriculum_manage(self):
        """Student or unauthenticated user cannot view or manage curriculum."""
        # Unauthenticated
        url = reverse("course_content_manage", kwargs={"course_id": self.course.course_id})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 302)

        # Logged in as student
        self.client.login(username="teststudent", password="testpassword123")
        response = self.client.get(url)
        self.assertEqual(response.status_code, 302)
        self.assertRedirects(response, reverse("instructor_courses"), target_status_code=302)

    def test_instructor_can_access_curriculum_manage_with_metrics(self):
        """Authorized instructor sees curriculum management dashboard and stats."""
        self.client.login(username="testinstructor", password="testpassword123")
        url = reverse("course_content_manage", kwargs={"course_id": self.course.course_id})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "course_content_manage.html")
        self.assertEqual(response.context["total_lessons"], 2)
        self.assertEqual(response.context["video_count"], 1)
        self.assertEqual(response.context["document_count"], 1)
        self.assertEqual(response.context["preview_count"], 1)
        self.assertContains(response, "Lesson 1: Introduction to Bootstrap")
        self.assertContains(response, "Lesson 2: Grid and Flexbox")

    def test_reorder_lessons_up_and_down(self):
        """Test moving lessons up and down."""
        self.client.login(username="testinstructor", password="testpassword123")
        
        # Lesson 2 is currently order 2. Move it up.
        reorder_up_url = reverse("course_content_reorder", kwargs={"content_id": self.lesson2.content_id, "direction": "up"})
        response = self.client.get(reorder_up_url)
        self.assertEqual(response.status_code, 302)

        self.lesson1.refresh_from_db()
        self.lesson2.refresh_from_db()
        self.assertEqual(self.lesson2.order, 1)
        self.assertEqual(self.lesson1.order, 2)

        # Now move lesson 2 back down
        reorder_down_url = reverse("course_content_reorder", kwargs={"content_id": self.lesson2.content_id, "direction": "down"})
        response = self.client.get(reorder_down_url)
        self.assertEqual(response.status_code, 302)

        self.lesson1.refresh_from_db()
        self.lesson2.refresh_from_db()
        self.assertEqual(self.lesson1.order, 1)
        self.assertEqual(self.lesson2.order, 2)

    def test_add_lesson_with_valid_pdf_notes(self):
        """Adding a lesson with a valid PDF file succeeds."""
        self.client.login(username="testinstructor", password="testpassword123")
        url = reverse("course_content_add", kwargs={"course_id": self.course.course_id})

        pdf_content = b"%PDF-1.4 Mock PDF content for testing course notes"
        pdf_file = SimpleUploadedFile("lecture_notes.pdf", pdf_content, content_type="application/pdf")

        data = {
            "title": "Lesson 3: Advanced Components",
            "content_type": "document",
            "order": 3,
            "duration": "30 mins",
            "notes_file": pdf_file,
            "description": "Deep dive into modals, tooltips, and carousels.",
        }

        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.course.contents.count(), 3)
        new_lesson = self.course.contents.get(order=3)
        self.assertEqual(new_lesson.title, "Lesson 3: Advanced Components")
        self.assertTrue(bool(new_lesson.notes_file))

    def test_add_lesson_with_invalid_file_extension_rejected(self):
        """Uploading an unauthorized file extension (.exe) triggers validation error."""
        self.client.login(username="testinstructor", password="testpassword123")
        url = reverse("course_content_add", kwargs={"course_id": self.course.course_id})

        bad_file = SimpleUploadedFile("danger.exe", b"executable bytes", content_type="application/octet-stream")

        data = {
            "title": "Lesson 4: Invalid File Test",
            "content_type": "document",
            "order": 4,
            "notes_file": bad_file,
        }

        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 200)
        self.assertFormError(response.context["form"], "notes_file", "Unsupported file format '.exe'. Allowed formats: PDF, DOCX, TXT, PPTX.")

    def test_delete_lesson(self):
        """Deleting a lesson removes it and redirects to management view."""
        self.client.login(username="testinstructor", password="testpassword123")
        delete_url = reverse("course_content_delete", kwargs={"content_id": self.lesson2.content_id})

        # GET shows confirm page
        get_response = self.client.get(delete_url)
        self.assertEqual(get_response.status_code, 200)
        self.assertTemplateUsed(get_response, "course_content_confirm_delete.html")
        self.assertContains(get_response, "Delete Lesson?")

        # POST confirms deletion
        post_response = self.client.post(delete_url)
        self.assertEqual(post_response.status_code, 302)
        self.assertFalse(CourseContent.objects.filter(content_id=self.lesson2.content_id).exists())


class AdminAuthenticationAndDashboardTests(TestCase):
    def setUp(self):
        self.client = Client()

        # Create admin/superuser
        self.admin_user = User.objects.create_superuser(
            username="masteradmin",
            email="admin@edulearn.com",
            password="adminpassword123"
        )
        # Deliberately don't create or set wrong profile initially to test healing

        # Create a regular student
        self.student_user = User.objects.create_user(
            username="regularstudent",
            email="student@edulearn.com",
            password="studentpassword123"
        )
        self.student_profile = UserProfile.objects.create(
            user=self.student_user,
            role="student"
        )
        from core.models import Student
        self.student_record = Student.objects.create(
            first_name="Regular",
            last_name="Learner",
            email="student@edulearn.com",
            phone="9988776655",
            address="123 Learning Lane"
        )

        # Create an instructor
        self.instructor_user = User.objects.create_user(
            username="mathguru",
            email="math@edulearn.com",
            password="mathpassword123"
        )
        self.instructor_profile = UserProfile.objects.create(
            user=self.instructor_user,
            role="instructor"
        )
        self.instructor_record = Instructor.objects.create(
            first_name="Alan",
            last_name="Turing",
            email="math@edulearn.com",
            phone="9876543210",
            specialization="Mathematics"
        )

        # Create course
        self.course = Course.objects.create(
            title="Advanced Algorithms",
            category="programming",
            price=Decimal("999.00"),
            description="Deep dive into algorithms",
            duration="15 hours",
            instructor=self.instructor_record,
            is_active=True
        )

        # Create enrollment
        from core.models import Enrollment, Payment
        self.enrollment = Enrollment.objects.create(
            student=self.student_record,
            course=self.course,
            status="active"
        )

        # Create payment
        self.payment = Payment.objects.create(
            student=self.student_record,
            razorpay_order_id="order_test_12345",
            razorpay_payment_id="pay_test_67890",
            amount=Decimal("999.00"),
            status="paid"
        )

    def test_admin_login_role_detection_and_redirection(self):
        """Superuser logging in is recognized as Admin, profile healed, redirected to /admin-dashboard/."""
        response = self.client.post(reverse("login"), {
            "username": "masteradmin",
            "password": "adminpassword123"
        })
        self.assertEqual(response.status_code, 302)
        self.assertRedirects(response, reverse("admin_dashboard"))

        # Verify profile was healed to role='admin'
        profile = UserProfile.objects.get(user=self.admin_user)
        self.assertEqual(profile.role, "admin")

        # Verify user dashboard displays Role: Administrator, NOT student
        dash_response = self.client.get(reverse("dashboard"))
        self.assertEqual(dash_response.status_code, 200)
        self.assertContains(dash_response, "Role: Administrator")
        self.assertNotContains(dash_response, "Role: Student")
        # Verify card links to /admin-dashboard/
        self.assertContains(dash_response, reverse("admin_dashboard"))
        # Verify visible link to Django admin is removed from UI
        self.assertNotContains(dash_response, 'href="/admin/"')
        # Verify built-in Django admin at /admin/ remains functional via direct URL
        admin_direct_resp = self.client.get("/admin/")
        self.assertIn(admin_direct_resp.status_code, [200, 302])

    def test_admin_dashboard_metrics_rendered(self):
        """Admin can access /admin-dashboard/ and live statistics are displayed."""
        self.client.login(username="masteradmin", password="adminpassword123")
        response = self.client.get(reverse("admin_dashboard"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "admin_dashboard.html")
        self.assertEqual(response.context["total_students"], 1)
        self.assertEqual(response.context["total_instructors"], 1)
        self.assertEqual(response.context["total_courses"], 1)
        self.assertEqual(response.context["total_enrollments"], 1)
        self.assertEqual(response.context["total_revenue"], Decimal("999.00"))
        self.assertIn("recent_instructors", response.context)
        self.assertContains(response, "EduLearn Operations Hub")
        self.assertContains(response, "Recent Students")
        self.assertContains(response, "Faculty Instructors")
        self.assertContains(response, "Course Catalog Overview")
        self.assertContains(response, "Lessons")
        self.assertContains(response, "Advanced Algorithms")

    def test_admin_management_subpages_accessible(self):
        """Admin can access all dedicated management subpages."""
        self.client.login(username="masteradmin", password="adminpassword123")

        for url_name in ["admin_students", "admin_instructors", "admin_courses", "admin_enrollments", "admin_payments"]:
            resp = self.client.get(reverse(url_name))
            self.assertEqual(resp.status_code, 200, f"Failed accessing {url_name}")

    def test_unauthorized_student_strictly_denied_from_admin_dashboard(self):
        """Regular student cannot access admin dashboard or subpages."""
        self.client.login(username="regularstudent", password="studentpassword123")

        for url_name in ["admin_dashboard", "admin_students", "admin_courses"]:
            resp = self.client.get(reverse(url_name))
            self.assertEqual(resp.status_code, 302)
            self.assertRedirects(resp, reverse("dashboard"))

    def test_unauthorized_instructor_strictly_denied_from_admin_dashboard(self):
        """Instructor cannot access custom admin dashboard."""
        self.client.login(username="mathguru", password="mathpassword123")
        resp = self.client.get(reverse("admin_dashboard"))
        self.assertEqual(resp.status_code, 302)
        self.assertRedirects(resp, reverse("dashboard"))

    def test_course_toggle_status_action(self):
        """Admin can toggle course between Active and Draft."""
        self.client.login(username="masteradmin", password="adminpassword123")
        toggle_url = reverse("admin_course_toggle_status", kwargs={"course_id": self.course.course_id})

        # Toggle to draft
        response = self.client.get(toggle_url)
        self.assertEqual(response.status_code, 302)
        self.course.refresh_from_db()
        self.assertFalse(self.course.is_active)

        # Toggle back to active
        response = self.client.get(toggle_url)
        self.assertEqual(response.status_code, 302)
        self.course.refresh_from_db()
        self.assertTrue(self.course.is_active)

    def test_enrollment_update_status_action(self):
        """Admin can change enrollment status."""
        self.client.login(username="masteradmin", password="adminpassword123")
        update_url = reverse("admin_enrollment_update_status", kwargs={"enrollment_id": self.enrollment.enrollment_id, "new_status": "completed"})

        response = self.client.get(update_url)
        self.assertEqual(response.status_code, 302)
        self.enrollment.refresh_from_db()
        self.assertEqual(self.enrollment.status, "completed")

    def test_django_builtin_admin_accessible(self):
        """Django built-in admin (/admin/) remains fully accessible."""
        self.client.login(username="masteradmin", password="adminpassword123")
        response = self.client.get("/admin/")
        self.assertEqual(response.status_code, 200)


class StudentAndInstructorModelTests(TestCase):
    """
    Test suite verifying Student and Instructor model functionality,
    methods, properties, and helper workflows.
    """

    def setUp(self):
        self.instructor = Instructor.objects.create(
            first_name="Ada",
            last_name="Lovelace",
            email="ada@edulearn.com",
            phone="9876543210",
            specialization="Computer Science",
        )
        self.student = Student.objects.create(
            first_name="Charles",
            last_name="Babbage",
            email="charles@edulearn.com",
            phone="9123456789",
        )
        self.course = Course.objects.create(
            title="Analytical Engines 101",
            category="programming",
            price=Decimal("499.00"),
            description="Introduction to computing hardware.",
            duration="6 weeks",
            instructor=self.instructor,
        )
        self.enrollment = Enrollment.objects.create(
            student=self.student,
            course=self.course,
            status="active",
        )
        self.payment = Payment.objects.create(
            student=self.student,
            razorpay_order_id="order_engine_001",
            razorpay_payment_id="pay_engine_001",
            amount=Decimal("499.00"),
            status="paid",
        )

    def test_student_properties_and_string_representation(self):
        """Verify Student __str__, full_name, enrolled_courses_count, and total_paid_amount."""
        self.assertEqual(str(self.student), "Charles Babbage")
        self.assertEqual(self.student.full_name, "Charles Babbage")
        self.assertEqual(self.student.enrolled_courses_count, 1)
        self.assertEqual(self.student.enrollments_count, 1)
        self.assertEqual(self.student.total_paid_amount, Decimal("499.00"))
        self.assertEqual(self.student.paid_total, Decimal("499.00"))
        self.assertIsNotNone(self.student.enrollment_date)

    def test_student_single_name_fallback(self):
        """Single name student does not contain trailing space and falls back gracefully."""
        single_student = Student.objects.create(
            first_name="Euclid",
            email="euclid@edulearn.com",
        )
        self.assertEqual(str(single_student), "Euclid")
        self.assertEqual(single_student.full_name, "Euclid")

    def test_instructor_properties_and_string_representation(self):
        """Verify Instructor __str__, full_name, courses_count, and students_count."""
        self.assertEqual(str(self.instructor), "Ada Lovelace")
        self.assertEqual(self.instructor.full_name, "Ada Lovelace")
        self.assertEqual(self.instructor.courses_count, 1)
        self.assertEqual(self.instructor.students_count, 1)
        self.assertIn(self.course, self.instructor.courses)

    def test_get_student_for_user_auto_healing(self):
        """A User with student role lacking Student record is safely auto-healed."""
        from core.views import get_student_for_user
        new_user = User.objects.create_user(
            username="healedstudent",
            email="healed@edulearn.com",
            password="testpassword123",
            first_name="Grace",
            last_name="Hopper",
        )
        UserProfile.objects.create(user=new_user, role="student")

        # Initially no Student record exists
        self.assertFalse(Student.objects.filter(email="healed@edulearn.com").exists())

        # Auto-healing creates Student profile
        student_obj = get_student_for_user(new_user)
        self.assertIsNotNone(student_obj)
        self.assertEqual(student_obj.email, "healed@edulearn.com")
        self.assertEqual(student_obj.full_name, "Grace Hopper")
        self.assertTrue(Student.objects.filter(email="healed@edulearn.com").exists())


class StudentAndInstructorListDirectoryViewsTests(TestCase):
    """
    Test suite verifying public / directory views listing all registered
    students and instructors.
    """

    def setUp(self):
        self.instructor1 = Instructor.objects.create(
            first_name="Marie",
            last_name="Curie",
            email="marie.curie@edulearn.com",
            phone="9876543210",
            specialization="Physics",
        )
        self.instructor2 = Instructor.objects.create(
            first_name="Albert",
            last_name="Einstein",
            email="albert.einstein@edulearn.com",
            phone="9876543211",
            specialization="Theoretical Physics",
        )
        self.student1 = Student.objects.create(
            first_name="Isaac",
            last_name="Newton",
            email="isaac.newton@edulearn.com",
            phone="9123456780",
            address="Cambridge",
        )
        self.student2 = Student.objects.create(
            first_name="Galileo",
            last_name="Galilei",
            email="galileo@edulearn.com",
            phone="9123456781",
            address="Pisa",
        )
        self.course = Course.objects.create(
            title="General Relativity",
            category="programming",
            price=Decimal("899.00"),
            description="Deep dive into modern physics.",
            duration="10 weeks",
            instructor=self.instructor2,
        )
        self.enrollment = Enrollment.objects.create(
            student=self.student1,
            course=self.course,
            status="active",
        )

    def test_instructor_list_view_renders_all_instructors(self):
        """instructor_list view returns 200, uses template, and displays all instructors."""
        response = self.client.get(reverse("instructor_list"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "instructor_list.html")
        self.assertContains(response, "Marie Curie")
        self.assertContains(response, "Albert Einstein")
        self.assertContains(response, "Theoretical Physics")

    def test_instructor_list_view_search_and_filter(self):
        """instructor_list search filters by name or specialization."""
        # Search by query
        response = self.client.get(reverse("instructor_list") + "?q=Curie")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Marie Curie")
        self.assertNotContains(response, "Albert Einstein")

        # Filter by specialization
        response_spec = self.client.get(reverse("instructor_list") + "?specialization=Physics")
        self.assertEqual(response_spec.status_code, 200)
        self.assertContains(response_spec, "Marie Curie")

    def test_student_list_view_renders_all_students(self):
        """student_list view returns 200, uses template, and displays all students."""
        response = self.client.get(reverse("student_list"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "student_list.html")
        self.assertContains(response, "Isaac Newton")
        self.assertContains(response, "Galileo Galilei")
        self.assertContains(response, "Cambridge")

    def test_student_list_view_search(self):
        """student_list search filters by student name."""
        response = self.client.get(reverse("student_list") + "?q=Isaac")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Isaac Newton")
        self.assertNotContains(response, "Galileo Galilei")

    def test_directory_view_renders_both_and_supports_tabs(self):
        """directory view returns 200 and supports all/instructors/students tabs."""
        # All members tab
        resp_all = self.client.get(reverse("directory"))
        self.assertEqual(resp_all.status_code, 200)
        self.assertTemplateUsed(resp_all, "directory.html")
        self.assertContains(resp_all, "Marie Curie")
        self.assertContains(resp_all, "Isaac Newton")

        # Instructors tab
        resp_inst = self.client.get(reverse("directory") + "?tab=instructors")
        self.assertEqual(resp_inst.status_code, 200)
        self.assertContains(resp_inst, "Marie Curie")

        # Students tab
        resp_stud = self.client.get(reverse("directory") + "?tab=students")
        self.assertEqual(resp_stud.status_code, 200)
        self.assertContains(resp_stud, "Isaac Newton")

    def test_instructor_directory_courses_button_links_by_id_and_filters_accurately(self):
        """Clicking Courses from instructor directory filters by instructor ID and excludes others/drafts."""
        extra_course = Course.objects.create(
            title="Quantum Mechanics",
            category="data_science",
            price=Decimal("1299.00"),
            description="Wave functions and quantum operators.",
            duration="8 weeks",
            instructor=self.instructor2,
            is_active=True,
        )
        draft_course = Course.objects.create(
            title="Unpublished Draft Course",
            category="programming",
            price=Decimal("499.00"),
            description="Draft not yet published.",
            duration="2 weeks",
            instructor=self.instructor2,
            is_active=False,
        )
        other_course = Course.objects.create(
            title="Radioactivity Basics",
            category="business",
            price=Decimal("599.00"),
            description="Foundational chemistry course.",
            duration="4 weeks",
            instructor=self.instructor1,
            is_active=True,
        )

        # 1. Verify instructor_list and directory render ?instructor=<id> links
        inst_res = self.client.get(reverse("instructor_list"))
        self.assertEqual(inst_res.status_code, 200)
        self.assertContains(inst_res, f'?instructor={self.instructor2.instructor_id}')
        self.assertContains(inst_res, f'?instructor={self.instructor1.instructor_id}')

        dir_res = self.client.get(reverse("directory"))
        self.assertContains(dir_res, f'?instructor={self.instructor2.instructor_id}')

        # 2. Filter by instructor2 ID: shows active courses for instructor2 only
        resp = self.client.get(reverse("course_list") + f"?instructor={self.instructor2.instructor_id}")
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Courses by Albert Einstein")
        self.assertContains(resp, "General Relativity")
        self.assertContains(resp, "Quantum Mechanics")
        self.assertContains(resp, "1299.00")
        self.assertNotContains(resp, "Unpublished Draft Course")
        self.assertNotContains(resp, "Radioactivity Basics")

        # 3. Search by instructor name (?q=Einstein) also returns Albert Einstein's active courses
        search_resp = self.client.get(reverse("course_list") + "?q=Einstein")
        self.assertEqual(search_resp.status_code, 200)
        self.assertContains(search_resp, "General Relativity")
        self.assertNotContains(search_resp, "Radioactivity Basics")

    def test_course_list_empty_state_for_instructor_without_published_courses(self):
        """Instructor with no published courses displays proper message on course_list."""
        Course.objects.create(
            title="Marie Draft Only",
            category="design",
            price=Decimal("399.00"),
            description="Only a draft.",
            duration="3 weeks",
            instructor=self.instructor1,
            is_active=False,
        )
        resp = self.client.get(reverse("course_list") + f"?instructor={self.instructor1.instructor_id}")
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "No published courses available for this instructor (Marie Curie).")
        self.assertNotContains(resp, "Marie Draft Only")
        self.assertNotContains(resp, "General Relativity")

        # Non-existent or malformed instructor ID safely yields empty state
        bad_resp = self.client.get(reverse("course_list") + "?instructor=999999")
        self.assertEqual(bad_resp.status_code, 200)
        self.assertContains(bad_resp, "No published courses available for this instructor.")
        self.assertNotContains(bad_resp, "General Relativity")


class ManageAllCoursesTests(TestCase):
    def setUp(self):
        self.client = Client()

        # Admin user
        self.admin_user = User.objects.create_superuser(
            username="adminuser",
            email="admin@example.com",
            password="adminpassword123"
        )
        UserProfile.objects.create(user=self.admin_user, role="admin")

        # Instructor user & profile
        self.inst_user = User.objects.create_user(
            username="prof_turing",
            email="alan.turing@example.com",
            password="turingpassword123"
        )
        UserProfile.objects.create(user=self.inst_user, role="instructor")
        self.instructor = Instructor.objects.create(
            first_name="Alan",
            last_name="Turing",
            email="alan.turing@example.com",
            specialization="Computation"
        )

        # Student user
        self.student_user = User.objects.create_user(
            username="student_user",
            email="student@example.com",
            password="studentpassword123"
        )
        UserProfile.objects.create(user=self.student_user, role="student")

        # Create active and draft courses
        self.active_course = Course.objects.create(
            title="Automata and Turing Machines",
            category="programming",
            price=Decimal("499.00"),
            description="Foundations of computer science.",
            duration="8 weeks",
            instructor=self.instructor,
            is_active=True
        )
        self.draft_course = Course.objects.create(
            title="Quantum Decryption Draft",
            category="data_science",
            price=Decimal("999.00"),
            description="Advanced cryptographic analysis.",
            duration="12 weeks",
            instructor=self.instructor,
            is_active=False
        )

    def test_anonymous_redirected(self):
        """Anonymous users must be redirected to login."""
        response = self.client.get(reverse("course_manage_all"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login/", response.url)

    def test_student_forbidden_redirect(self):
        """Regular students cannot access course management table."""
        self.client.login(username="student_user", password="studentpassword123")
        response = self.client.get(reverse("course_manage_all"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("/courses/", response.url)

    def test_instructor_access_and_renders_actions(self):
        """Instructor can access and sees Edit & Delete options for their courses."""
        self.client.login(username="prof_turing", password="turingpassword123")
        response = self.client.get(reverse("course_manage_all"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "course_manage_all.html")
        self.assertContains(response, "Automata and Turing Machines")
        self.assertContains(response, "Quantum Decryption Draft")
        # Check that Edit and Delete action URLs are present
        self.assertContains(response, reverse("course_edit", args=[self.active_course.course_id]))
        self.assertContains(response, reverse("course_delete", args=[self.active_course.course_id]))

    def test_search_filter(self):
        """Search query filters by course title."""
        self.client.login(username="prof_turing", password="turingpassword123")
        response = self.client.get(reverse("course_manage_all") + "?q=Automata")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Automata and Turing Machines")
        self.assertNotContains(response, "Quantum Decryption Draft")

    def test_status_filter(self):
        """Status filter separates active and draft courses."""
        self.client.login(username="prof_turing", password="turingpassword123")
        resp_active = self.client.get(reverse("course_manage_all") + "?status=active")
        self.assertEqual(resp_active.status_code, 200)
        self.assertContains(resp_active, "Automata and Turing Machines")
        self.assertNotContains(resp_active, "Quantum Decryption Draft")

        resp_draft = self.client.get(reverse("course_manage_all") + "?status=inactive")
        self.assertEqual(resp_draft.status_code, 200)
        self.assertContains(resp_draft, "Quantum Decryption Draft")
        self.assertNotContains(resp_draft, "Automata and Turing Machines")


class UserDeactivationReactivationTests(TestCase):
    def setUp(self):
        self.client = Client()

        # Admin user
        self.admin_user = User.objects.create_superuser(
            username="admin_boss",
            email="admin.boss@example.com",
            password="adminpassword123"
        )
        UserProfile.objects.create(user=self.admin_user, role="admin")

        # Standard student user & Student record
        self.student_user = User.objects.create_user(
            username="active_student",
            email="student.test@example.com",
            password="studentpassword123"
        )
        UserProfile.objects.create(user=self.student_user, role="student")
        self.student = Student.objects.create(
            first_name="Active",
            last_name="Learner",
            email="student.test@example.com",
        )

    def test_admin_can_deactivate_and_reactivate_user(self):
        """Admin can toggle user active state between False and True."""
        self.client.login(username="admin_boss", password="adminpassword123")

        # 1. Deactivate
        resp_deact = self.client.get(reverse("admin_user_toggle_status", args=[self.student_user.id]))
        self.assertEqual(resp_deact.status_code, 302)
        self.student_user.refresh_from_db()
        self.assertFalse(self.student_user.is_active)

        # 2. Reactivate
        resp_react = self.client.get(reverse("admin_user_toggle_status", args=[self.student_user.id]))
        self.assertEqual(resp_react.status_code, 302)
        self.student_user.refresh_from_db()
        self.assertTrue(self.student_user.is_active)

    def test_admin_cannot_deactivate_self(self):
        """Admin cannot deactivate their own administrative account."""
        self.client.login(username="admin_boss", password="adminpassword123")
        resp = self.client.get(reverse("admin_user_toggle_status", args=[self.admin_user.id]))
        self.assertEqual(resp.status_code, 302)
        self.admin_user.refresh_from_db()
        self.assertTrue(self.admin_user.is_active)

    def test_non_admin_cannot_toggle_user_status(self):
        """Non-admin user is rejected when trying to toggle account status."""
        self.client.login(username="active_student", password="studentpassword123")
        resp = self.client.get(reverse("admin_user_toggle_status", args=[self.student_user.id]))
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/dashboard/", resp.url)
        self.student_user.refresh_from_db()
        self.assertTrue(self.student_user.is_active)

    def test_deactivated_user_login_fails_with_message(self):
        """Deactivated user receives clear notification that account is deactivated."""
        self.student_user.is_active = False
        self.student_user.save()

        response = self.client.post(reverse("login"), {
            "username": "active_student",
            "password": "studentpassword123"
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Your account has been deactivated")


class AdminFilterAndSearchTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.admin_user = User.objects.create_superuser(
            username="admin_search",
            email="admin.search@example.com",
            password="adminpassword123"
        )
        UserProfile.objects.create(user=self.admin_user, role="admin")

        self.student1 = Student.objects.create(
            first_name="Alice",
            last_name="Wonderland",
            email="alice@example.com"
        )
        self.student2 = Student.objects.create(
            first_name="Bob",
            last_name="Builder",
            email="bob@example.com"
        )
        self.user_alice = User.objects.create_user(
            username="alice",
            email="alice@example.com",
            password="password123",
            is_active=True
        )
        self.user_bob = User.objects.create_user(
            username="bob",
            email="bob@example.com",
            password="password123",
            is_active=False
        )

        self.instructor = Instructor.objects.create(
            first_name="Grace",
            last_name="Hopper",
            email="grace@example.com",
            specialization="Computer Science"
        )
        self.course_free = Course.objects.create(
            title="Intro to Programming",
            category="programming",
            price=0,
            duration="2 hours",
            instructor=self.instructor,
            is_active=True
        )
        self.course_paid = Course.objects.create(
            title="Advanced Algorithms",
            category="data_science",
            price=999,
            duration="10 hours",
            instructor=self.instructor,
            is_active=True
        )

    def test_django_admin_changelist_pages_load(self):
        """Django admin changelist pages with filters and search load with 200 OK."""
        self.client.login(username="admin_search", password="adminpassword123")
        for model in ["student", "instructor", "course", "enrollment", "payment"]:
            url = reverse(f"admin:core_{model}_changelist")
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200)

    def test_django_admin_student_custom_filter(self):
        """Custom StudentAccountStatusFilter filters active and deactivated students in Django admin."""
        self.client.login(username="admin_search", password="adminpassword123")
        url = reverse("admin:core_student_changelist")

        resp_active = self.client.get(url + "?account_status=active")
        self.assertEqual(resp_active.status_code, 200)
        self.assertContains(resp_active, "alice@example.com")
        self.assertNotContains(resp_active, "bob@example.com")

        resp_deact = self.client.get(url + "?account_status=deactivated")
        self.assertEqual(resp_deact.status_code, 200)
        self.assertContains(resp_deact, "bob@example.com")
        self.assertNotContains(resp_deact, "alice@example.com")

    def test_django_admin_course_price_tier_filter(self):
        """CoursePriceTierFilter separates free and paid courses in Django admin."""
        self.client.login(username="admin_search", password="adminpassword123")
        url = reverse("admin:core_course_changelist")

        resp_free = self.client.get(url + "?price_tier=free")
        self.assertEqual(resp_free.status_code, 200)
        self.assertContains(resp_free, "Intro to Programming")
        self.assertNotContains(resp_free, "Advanced Algorithms")

        resp_paid = self.client.get(url + "?price_tier=500_to_1500")
        self.assertEqual(resp_paid.status_code, 200)
        self.assertContains(resp_paid, "Advanced Algorithms")
        self.assertNotContains(resp_paid, "Intro to Programming")


class CustomDashboardSearchAndSortTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.admin = User.objects.create_superuser(
            username="admin_dash_sort",
            email="admin.dash@example.com",
            password="adminpassword123"
        )
        UserProfile.objects.create(user=self.admin, role="admin")

        self.st1 = Student.objects.create(first_name="Zara", last_name="Alpha", email="zara@example.com")
        self.st2 = Student.objects.create(first_name="Aaron", last_name="Beta", email="aaron@example.com")

        self.inst1 = Instructor.objects.create(first_name="Zoe", last_name="X", email="zoe@example.com")
        self.inst2 = Instructor.objects.create(first_name="Alan", last_name="Y", email="alan@example.com")

        self.c1 = Course.objects.create(
            title="Zenith AI",
            category="data_science",
            price=2000,
            duration="5 hours",
            instructor=self.inst1
        )
        self.c2 = Course.objects.create(
            title="Alpha Web Dev",
            category="web_development",
            price=500,
            duration="3 hours",
            instructor=self.inst2
        )

    def test_admin_students_sort_and_search(self):
        """Students can be sorted by name A-Z and filtered by search query."""
        self.client.login(username="admin_dash_sort", password="adminpassword123")

        # Sort name ascending
        resp = self.client.get(reverse("admin_students") + "?sort=name_asc")
        self.assertEqual(resp.status_code, 200)
        students = resp.context["students"]
        self.assertEqual(students[0].first_name, "Aaron")
        self.assertEqual(students[1].first_name, "Zara")

        # Search query
        resp_q = self.client.get(reverse("admin_students") + "?q=Zara")
        self.assertEqual(resp_q.status_code, 200)
        self.assertEqual(len(resp_q.context["students"]), 1)
        self.assertEqual(resp_q.context["students"][0].first_name, "Zara")

    def test_admin_courses_sort_and_category_filter(self):
        """Courses can be sorted by price ascending/descending and filtered by category."""
        self.client.login(username="admin_dash_sort", password="adminpassword123")

        # Sort price asc
        resp_price = self.client.get(reverse("admin_courses") + "?sort=price_asc")
        self.assertEqual(resp_price.status_code, 200)
        courses = list(resp_price.context["courses"])
        self.assertEqual(courses[0].title, "Alpha Web Dev")
        self.assertEqual(courses[1].title, "Zenith AI")

        # Category filter
        resp_cat = self.client.get(reverse("admin_courses") + "?category=data_science")
        self.assertEqual(resp_cat.status_code, 200)
        cat_courses = list(resp_cat.context["courses"])
        self.assertEqual(len(cat_courses), 1)
        self.assertEqual(cat_courses[0].title, "Zenith AI")

    def test_admin_enrollments_status_dropdown_filter_and_search(self):
        """Enrollments page renders dropdown filter and handles status and search query."""
        from .models import Enrollment
        self.client.login(username="admin_dash_sort", password="adminpassword123")
        e1 = Enrollment.objects.create(student=self.st1, course=self.c1, status="active")
        e2 = Enrollment.objects.create(student=self.st2, course=self.c2, status="completed")

        # Test dropdown markup exists
        resp = self.client.get(reverse("admin_enrollments"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, '<select name="status"')
        self.assertContains(resp, 'All Records')
        self.assertEqual(len(resp.context["enrollments"]), 2)

        # Test filtering by status=active
        resp_active = self.client.get(reverse("admin_enrollments") + "?status=active")
        self.assertEqual(resp_active.status_code, 200)
        active_list = list(resp_active.context["enrollments"])
        self.assertEqual(len(active_list), 1)
        self.assertEqual(active_list[0].enrollment_id, e1.enrollment_id)

        # Test search by student name
        resp_search = self.client.get(reverse("admin_enrollments") + "?q=Aaron")
        self.assertEqual(resp_search.status_code, 200)
        search_list = list(resp_search.context["enrollments"])
        self.assertEqual(len(search_list), 1)
        self.assertEqual(search_list[0].enrollment_id, e2.enrollment_id)

    def test_admin_payments_status_dropdown_filter_and_search(self):
        """Payments page renders dropdown filter and handles status and search query."""
        from .models import Payment
        self.client.login(username="admin_dash_sort", password="adminpassword123")
        p1 = Payment.objects.create(
            student=self.st1,
            amount=Decimal("2000.00"),
            status="paid",
            razorpay_order_id="order_aaa_111",
            razorpay_payment_id="pay_aaa_111"
        )
        p2 = Payment.objects.create(
            student=self.st2,
            amount=Decimal("500.00"),
            status="created",
            razorpay_order_id="order_bbb_222"
        )

        # Test dropdown markup exists
        resp = self.client.get(reverse("admin_payments"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, '<select name="status"')
        self.assertContains(resp, 'All Orders')
        self.assertEqual(len(resp.context["payments"]), 2)

        # Test filtering by status=paid
        resp_paid = self.client.get(reverse("admin_payments") + "?status=paid")
        self.assertEqual(resp_paid.status_code, 200)
        paid_list = list(resp_paid.context["payments"])
        self.assertEqual(len(paid_list), 1)
        self.assertEqual(paid_list[0].payment_id, p1.payment_id)

        # Test search by order id
        resp_search = self.client.get(reverse("admin_payments") + "?q=order_bbb_222")
        self.assertEqual(resp_search.status_code, 200)
        search_list = list(resp_search.context["payments"])
        self.assertEqual(len(search_list), 1)
        self.assertEqual(search_list[0].payment_id, p2.payment_id)

    def test_admin_can_delete_student_and_delete_button_renders(self):
        """Administrator can delete a student and delete button is rendered in the student directory."""
        from .models import Enrollment
        self.client.login(username="admin_dash_sort", password="adminpassword123")

        # Create a student with a linked User
        st_user = User.objects.create_user(
            username="student_to_delete",
            email="delete.me@example.com",
            password="password123"
        )
        UserProfile.objects.create(user=st_user, role="student")
        st = Student.objects.create(
            first_name="Delete",
            last_name="Target",
            email="delete.me@example.com"
        )
        Enrollment.objects.create(student=st, course=self.c1, status="active")

        # Verify page renders delete button with confirmation
        resp = self.client.get(reverse("admin_students"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, f'admin-dashboard/students/{st.student_id}/delete/')
        self.assertContains(resp, 'Delete')

        # Perform deletion
        del_resp = self.client.get(reverse("admin_student_delete", args=[st.student_id]), follow=True)
        self.assertEqual(del_resp.status_code, 200)

        # Verify Student record and User are deleted
        self.assertFalse(Student.objects.filter(student_id=st.student_id).exists())
        self.assertFalse(User.objects.filter(id=st_user.id).exists())
        self.assertFalse(Enrollment.objects.filter(student=st).exists())

    def test_admin_can_delete_instructor_and_courses_are_preserved(self):
        """Administrator can delete an instructor and assigned courses are preserved."""
        self.client.login(username="admin_dash_sort", password="adminpassword123")

        inst_user = User.objects.create_user(
            username="inst_to_delete",
            email="inst.del@example.com",
            password="password123"
        )
        UserProfile.objects.create(user=inst_user, role="instructor")
        inst = Instructor.objects.create(
            first_name="Archimedes",
            last_name="Syracuse",
            email="inst.del@example.com"
        )
        course = Course.objects.create(
            title="Buoyancy and Levers",
            category="other",
            price=100,
            duration="2 hours",
            instructor=inst
        )

        # Verify page renders delete button
        resp = self.client.get(reverse("admin_instructors"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, f'admin-dashboard/instructors/{inst.instructor_id}/delete/')

        # Perform deletion
        del_resp = self.client.get(reverse("admin_instructor_delete", args=[inst.instructor_id]), follow=True)
        self.assertEqual(del_resp.status_code, 200)

        # Verify instructor deleted but course preserved with instructor=None
        self.assertFalse(Instructor.objects.filter(instructor_id=inst.instructor_id).exists())
        self.assertFalse(User.objects.filter(id=inst_user.id).exists())
        course.refresh_from_db()
        self.assertIsNone(course.instructor)
        self.assertEqual(course.title, "Buoyancy and Levers")

    def test_admin_cannot_delete_superuser_account(self):
        """Safeguard prevents deleting superuser account."""
        self.client.login(username="admin_dash_sort", password="adminpassword123")
        # Create student record that shares email with admin
        st_admin = Student.objects.create(
            first_name="Admin",
            last_name="Sort",
            email="admin.dash@example.com"
        )
        resp = self.client.get(reverse("admin_student_delete", args=[st_admin.student_id]), follow=True)
        self.assertEqual(resp.status_code, 200)
        # Student should not be deleted, admin should not be deleted
        self.assertTrue(User.objects.filter(id=self.admin.id).exists())


class StudentModelAndProfileTests(TestCase):
    def setUp(self):
        self.client = Client()
        # Student user
        self.student_user = User.objects.create_user(
            username="john_doe",
            email="john.doe@example.com",
            password="securepassword123",
            first_name="John",
            last_name="Doe",
        )
        UserProfile.objects.create(user=self.student_user, role="student")
        self.student = Student.objects.create(
            first_name="John",
            last_name="Doe",
            email="john.doe@example.com",
            phone="+919876543210",
            address="Mumbai, India",
            bio="Aspiring full-stack engineer and Python enthusiast.",
        )

        # Other student for email collision test
        self.other_user = User.objects.create_user(
            username="jane_smith",
            email="jane.smith@example.com",
            password="securepassword123",
        )
        UserProfile.objects.create(user=self.other_user, role="student")
        self.other_student = Student.objects.create(
            first_name="Jane",
            last_name="Smith",
            email="jane.smith@example.com",
        )

        # Admin user
        self.admin_user = User.objects.create_superuser(
            username="super_admin",
            email="admin@example.com",
            password="adminpassword123",
        )
        UserProfile.objects.create(user=self.admin_user, role="admin")

        # Instructor & Course
        self.instructor = Instructor.objects.create(
            first_name="Guido",
            last_name="Rossum",
            email="guido@example.com",
        )
        self.course = Course.objects.create(
            title="Mastering Django 5",
            category="web_development",
            price=1499,
            duration="20 hours",
            instructor=self.instructor,
        )
        self.enrollment = Enrollment.objects.create(
            student=self.student,
            course=self.course,
            status="active",
        )

    def test_student_model_properties_and_str(self):
        """Student model string representation, full_name, and user link."""
        self.assertEqual(str(self.student), "John Doe")
        self.assertEqual(self.student.full_name, "John Doe")
        self.assertEqual(self.student.user, self.student_user)
        self.assertEqual(self.student.enrolled_courses_count, 1)

    def test_student_profile_displays_quiz_history(self):
        """Student profile page displays quiz attempts, scores, and review links."""
        quiz = Quiz.objects.create(
            course=self.course,
            title="Django ORM Master Quiz",
            description="Test your queries",
            pass_percentage=60,
            time_limit_minutes=15,
        )
        attempt = QuizAttempt.objects.create(
            quiz=quiz,
            student=self.student,
            score=Decimal("8.00"),
            total_marks=Decimal("10.00"),
            percentage=Decimal("80.00"),
            passed=True,
            time_spent_seconds=145,
        )

        self.client.login(username="john_doe", password="securepassword123")
        response = self.client.get(reverse("student_profile"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Quiz Attempt History")
        self.assertContains(response, "Django ORM Master Quiz")
        self.assertContains(response, "80.00%")
        self.assertContains(response, "Passed")
        self.assertContains(response, reverse("quiz_result", args=[attempt.attempt_id]))
        self.assertEqual(response.context["total_quiz_attempts"], 1)
        self.assertEqual(response.context["passed_quiz_attempts"], 1)
        self.assertEqual(response.context["average_quiz_score"], Decimal("80.0"))

    def test_student_quiz_attempt_model_properties(self):
        """Student and QuizAttempt model helper properties for quiz history."""
        quiz = Quiz.objects.create(
            course=self.course,
            title="Django Models Quiz",
            pass_percentage=70,
        )
        attempt1 = QuizAttempt.objects.create(
            quiz=quiz,
            student=self.student,
            score=Decimal("8.00"),
            total_marks=Decimal("10.00"),
            percentage=Decimal("80.00"),
            passed=True,
            time_spent_seconds=90,
        )
        attempt2 = QuizAttempt.objects.create(
            quiz=quiz,
            student=self.student,
            score=Decimal("5.00"),
            total_marks=Decimal("10.00"),
            percentage=Decimal("50.00"),
            passed=False,
            time_spent_seconds=45,
        )

        self.assertEqual(self.student.quiz_attempts_count, 2)
        self.assertEqual(self.student.passed_quiz_attempts_count, 1)
        self.assertEqual(self.student.average_quiz_score, Decimal("65.0"))
        self.assertEqual(attempt1.formatted_time_spent, "1m 30s")
        self.assertEqual(attempt2.formatted_time_spent, "45s")

    def test_student_profile_view_requires_login(self):
        """Unauthenticated user is redirected to login page when accessing profile."""
        response = self.client.get(reverse("student_profile"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response.url)

    def test_student_profile_view_loads_for_student(self):
        """Authenticated student can view their profile with courses, bio, and stats."""
        self.client.login(username="john_doe", password="securepassword123")
        response = self.client.get(reverse("student_profile"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "John Doe")
        self.assertContains(response, "Aspiring full-stack engineer")
        self.assertContains(response, "Mastering Django 5")
        self.assertEqual(response.context["total_enrolled"], 1)

    def test_student_profile_edit_form_get(self):
        """Edit profile form loads with current student data pre-filled."""
        self.client.login(username="john_doe", password="securepassword123")
        response = self.client.get(reverse("student_profile_edit"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "John")
        self.assertContains(response, "Doe")
        self.assertContains(response, "john.doe@example.com")
        self.assertContains(response, "Aspiring full-stack engineer")

    def test_student_profile_edit_form_post_success(self):
        """Submitting valid profile form updates Student model and auth.User."""
        self.client.login(username="john_doe", password="securepassword123")
        update_data = {
            "first_name": "Johnny",
            "last_name": "Doestar",
            "email": "johnny.doestar@example.com",
            "phone": "+919999888877",
            "date_of_birth": "2000-05-15",
            "address": "Bangalore, Karnataka",
            "bio": "Updated bio: Full-stack developer in training.",
        }
        response = self.client.post(reverse("student_profile_edit"), update_data)
        self.assertRedirects(response, reverse("student_profile"))

        # Verify Student model was updated
        self.student.refresh_from_db()
        self.assertEqual(self.student.first_name, "Johnny")
        self.assertEqual(self.student.last_name, "Doestar")
        self.assertEqual(self.student.email, "johnny.doestar@example.com")
        self.assertEqual(self.student.phone, "+919999888877")
        self.assertEqual(str(self.student.date_of_birth), "2000-05-15")
        self.assertEqual(self.student.address, "Bangalore, Karnataka")
        self.assertEqual(self.student.bio, "Updated bio: Full-stack developer in training.")

        # Verify auth.User was synchronized
        self.student_user.refresh_from_db()
        self.assertEqual(self.student_user.first_name, "Johnny")
        self.assertEqual(self.student_user.last_name, "Doestar")
        self.assertEqual(self.student_user.email, "johnny.doestar@example.com")

    def test_student_profile_edit_duplicate_email_fails(self):
        """Attempting to use an email already taken by another user fails with validation error."""
        self.client.login(username="john_doe", password="securepassword123")
        update_data = {
            "first_name": "Johnny",
            "last_name": "Doe",
            "email": "jane.smith@example.com",  # Already taken
            "phone": "+919999888877",
            "address": "Delhi",
            "bio": "Testing duplicate email",
        }
        response = self.client.post(reverse("student_profile_edit"), update_data)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "This email is already associated with another account")

        # Verify no changes made
        self.student.refresh_from_db()
        self.assertEqual(self.student.email, "john.doe@example.com")

    def test_admin_can_view_student_profile_detail(self):
        """Admin can view any student's profile via student_profile_detail."""
        self.client.login(username="super_admin", password="adminpassword123")
        url = reverse("student_profile_detail", args=[self.student.student_id])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "John Doe")

    def test_unauthenticated_profile_redirects_to_custom_login_not_404(self):
        """Unauthenticated access to profile redirects to /login/?next=/profile/ (never 404)."""
        response = self.client.get("/profile/")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, "/login/?next=/profile/")

    def test_accounts_login_redirects_to_login_with_query_params(self):
        """Legacy /accounts/login/?next=/profile/ smoothly redirects to /login/?next=/profile/."""
        response = self.client.get("/accounts/login/?next=/profile/")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, "/login/?next=/profile/")

    def test_deactivated_logged_in_student_redirected_with_message(self):
        """A student deactivated while logged in is safely redirected to login with an alert, no 404."""
        self.client.login(username="john_doe", password="securepassword123")

        # Admin deactivates student
        self.student_user.is_active = False
        self.student_user.save()

        # Student attempts to navigate to /profile/
        response = self.client.get("/profile/", follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn("/login/", response.request["PATH_INFO"])
        self.assertContains(response, "Your account has been deactivated by an administrator")

    def test_student_profile_edit_page_contains_preview_ui_and_enctype(self):
        """Edit profile template renders multipart form, preview UI, and file input."""
        self.client.login(username="john_doe", password="securepassword123")
        response = self.client.get(reverse("student_profile_edit"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'enctype="multipart/form-data"')
        self.assertContains(response, 'id="id_profile_picture"')
        self.assertContains(response, 'id="previewImg"')
        self.assertContains(response, 'id="previewFallback"')
        self.assertContains(response, 'id="pictureDropzone"')
        self.assertContains(response, "Profile Picture")

    def test_student_can_upload_valid_profile_picture(self):
        """Student can upload a valid image file, which is saved to Student.profile_picture."""
        import io
        from PIL import Image

        self.client.login(username="john_doe", password="securepassword123")

        img_byte_arr = io.BytesIO()
        img = Image.new("RGB", (100, 100), color="green")
        img.save(img_byte_arr, format="PNG")
        uploaded_image = SimpleUploadedFile(
            name="avatar.png",
            content=img_byte_arr.getvalue(),
            content_type="image/png"
        )

        update_data = {
            "first_name": "John",
            "last_name": "Doe",
            "email": "john.doe@example.com",
            "phone": "+919876543210",
            "bio": "Studying with a new avatar!",
            "profile_picture": uploaded_image,
        }

        response = self.client.post(reverse("student_profile_edit"), update_data, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Your student profile has been updated successfully!")

        self.student.refresh_from_db()
        self.assertTrue(bool(self.student.profile_picture))
        self.assertIn("profile_pics/", self.student.profile_picture.name)

        # Profile page should now render the image tag
        profile_response = self.client.get(reverse("student_profile"))
        self.assertContains(profile_response, self.student.profile_picture.url)

        # Clean up uploaded file
        if self.student.profile_picture:
            self.student.profile_picture.delete(save=False)

    def test_student_profile_picture_invalid_file_rejected(self):
        """Uploading a non-image file fails form validation."""
        self.client.login(username="john_doe", password="securepassword123")

        invalid_file = SimpleUploadedFile(
            name="document.txt",
            content=b"This is a text file, not an image.",
            content_type="text/plain"
        )

        update_data = {
            "first_name": "John",
            "last_name": "Doe",
            "email": "john.doe@example.com",
            "profile_picture": invalid_file,
        }

        response = self.client.post(reverse("student_profile_edit"), update_data)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "The uploaded file is not a valid image")

    def test_student_can_clear_profile_picture(self):
        """Student can remove their uploaded profile picture."""
        import io
        from PIL import Image

        self.client.login(username="john_doe", password="securepassword123")

        # Set an initial picture
        img_byte_arr = io.BytesIO()
        img = Image.new("RGB", (50, 50), color="blue")
        img.save(img_byte_arr, format="PNG")
        uploaded_image = SimpleUploadedFile(
            name="initial_avatar.png",
            content=img_byte_arr.getvalue(),
            content_type="image/png"
        )
        self.student.profile_picture = uploaded_image
        self.student.save()
        self.assertTrue(bool(self.student.profile_picture))

        # Clear it via form
        clear_data = {
            "first_name": "John",
            "last_name": "Doe",
            "email": "john.doe@example.com",
            "clear_profile_picture": "on",
        }
        response = self.client.post(reverse("student_profile_edit"), clear_data, follow=True)
        self.assertEqual(response.status_code, 200)

        self.student.refresh_from_db()
        self.assertFalse(bool(self.student.profile_picture))

    def test_student_profile_edit_renders_security_password_card(self):
        self.client.login(username="john_doe", password="securepassword123")
        response = self.client.get(reverse("student_profile_edit"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Security &amp; Password")
        self.assertContains(response, 'id="id_current_password"')
        self.assertContains(response, 'id="id_new_password"')
        self.assertContains(response, 'id="id_confirm_new_password"')
        self.assertContains(response, "Update Password")

    def test_student_change_password_validation_errors(self):
        self.client.login(username="john_doe", password="securepassword123")

        # 1. Incorrect current password
        bad_current = self.client.post(reverse("student_profile_edit"), {
            "form_action": "change_password",
            "current_password": "wrongpassword",
            "new_password": "StrongNewPassword!987",
            "confirm_new_password": "StrongNewPassword!987",
        })
        self.assertEqual(bad_current.status_code, 200)
        self.assertContains(bad_current, "Current password is incorrect.")
        self.student_user.refresh_from_db()
        self.assertTrue(self.student_user.check_password("securepassword123"))

        # 2. Mismatched new passwords
        mismatch = self.client.post(reverse("student_profile_edit"), {
            "form_action": "change_password",
            "current_password": "securepassword123",
            "new_password": "StrongNewPassword!987",
            "confirm_new_password": "DifferentPassword!123",
        })
        self.assertEqual(mismatch.status_code, 200)
        self.assertContains(mismatch, "New password and Confirm New Password do not match.")
        self.student_user.refresh_from_db()
        self.assertTrue(self.student_user.check_password("securepassword123"))

        # 3. Weak password blocked by Django validators
        weak = self.client.post(reverse("student_profile_edit"), {
            "form_action": "change_password",
            "current_password": "securepassword123",
            "new_password": "123",
            "confirm_new_password": "123",
        })
        self.assertEqual(weak.status_code, 200)
        self.student_user.refresh_from_db()
        self.assertTrue(self.student_user.check_password("securepassword123"))

    def test_student_change_password_success_keeps_session_active(self):
        self.client.login(username="john_doe", password="securepassword123")
        response = self.client.post(
            reverse("student_profile_edit"),
            {
                "form_action": "change_password",
                "current_password": "securepassword123",
                "new_password": "EduLearnStrongPass!2026",
                "confirm_new_password": "EduLearnStrongPass!2026",
            },
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Your password has been updated successfully!")

        self.student_user.refresh_from_db()
        self.assertTrue(self.student_user.check_password("EduLearnStrongPass!2026"))
        self.assertFalse(self.student_user.check_password("securepassword123"))

        # Session stays authenticated after password update
        profile_resp = self.client.get(reverse("student_profile"))
        self.assertEqual(profile_resp.status_code, 200)

        # Fresh login succeeds with new password
        self.client.logout()
        self.assertTrue(self.client.login(username="john_doe", password="EduLearnStrongPass!2026"))


class ContactInstructorTests(TestCase):
    def setUp(self):
        self.client = Client()

        # Instructor user & record
        self.instructor_user = User.objects.create_user(
            username="prof_smith",
            email="prof.smith@example.com",
            password="securepassword123",
            first_name="Alan",
            last_name="Smith"
        )
        self.instructor_profile = UserProfile.objects.create(
            user=self.instructor_user,
            role="instructor"
        )
        self.instructor = Instructor.objects.create(
            first_name="Alan",
            last_name="Smith",
            email="prof.smith@example.com",
            specialization="Machine Learning & Data Science",
            phone="+919876543210"
        )

        # Course by this instructor
        self.course = Course.objects.create(
            title="Introduction to Machine Learning",
            description="Learn machine learning basics.",
            category="Data Science",
            price=Decimal("999.00"),
            duration="8 Weeks",
            is_active=True,
            instructor=self.instructor
        )

        # Student user & record
        self.student_user = User.objects.create_user(
            username="student_alice",
            email="alice@example.com",
            password="studentpassword123",
            first_name="Alice",
            last_name="Wonder"
        )
        self.student_profile = UserProfile.objects.create(
            user=self.student_user,
            role="student"
        )
        self.student = Student.objects.create(
            first_name="Alice",
            last_name="Wonder",
            email="alice@example.com",
            phone="+919876543211"
        )

    def test_contact_instructor_page_get_unauthenticated(self):
        """Unauthenticated visitor can view the contact instructor form."""
        url = reverse("contact_instructor", args=[self.instructor.instructor_id])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Alan Smith")
        self.assertContains(response, "Machine Learning")
        self.assertContains(response, "Send a Message to Alan")
        self.assertContains(response, 'name="sender_name"')
        self.assertContains(response, 'name="sender_email"')
        self.assertContains(response, 'name="subject"')
        self.assertContains(response, 'name="message"')

    def test_contact_instructor_page_get_authenticated_prefills_data(self):
        """Authenticated user sees their name and email pre-filled."""
        self.client.login(username="student_alice", password="studentpassword123")
        url = reverse("contact_instructor", args=[self.instructor.instructor_id])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'value="Alice Wonder"')
        self.assertContains(response, 'value="alice@example.com"')

    def test_contact_instructor_page_with_course_id_preselects_course(self):
        """Passing course_id query parameter preselects that course in the form."""
        url = f"{reverse('contact_instructor', args=[self.instructor.instructor_id])}?course_id={self.course.course_id}"
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f'value="{self.course.course_id}" selected')

    def test_contact_instructor_post_success(self):
        """Submitting a valid message creates an InstructorMessage and sends an email."""
        mail.outbox = []
        url = reverse("contact_instructor", args=[self.instructor.instructor_id])
        post_data = {
            "sender_name": "Bob Learner",
            "sender_email": "bob.learner@example.com",
            "course": self.course.course_id,
            "subject": "Question about course prerequisites",
            "message": "Hello professor, do I need to know Python before starting this course?",
        }
        response = self.client.post(url, post_data, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Your message has been delivered to Instructor Alan Smith!")

        # Verify database record
        msg = InstructorMessage.objects.filter(instructor=self.instructor).first()
        self.assertIsNotNone(msg)
        self.assertEqual(msg.sender_name, "Bob Learner")
        self.assertEqual(msg.sender_email, "bob.learner@example.com")
        self.assertEqual(msg.subject, "Question about course prerequisites")
        self.assertIn("do I need to know Python", msg.message)
        self.assertEqual(msg.course, self.course)
        self.assertFalse(msg.is_read)

        # Verify email was dispatched
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [self.instructor.email])
        self.assertIn("Question about course prerequisites", mail.outbox[0].subject)

    def test_contact_instructor_post_validation_error_short_message(self):
        """Submitting a message shorter than 10 characters raises validation error."""
        url = reverse("contact_instructor", args=[self.instructor.instructor_id])
        post_data = {
            "sender_name": "Bob Learner",
            "sender_email": "bob@example.com",
            "subject": "Hi",
            "message": "Short",  # Under 10 characters
        }
        response = self.client.post(url, post_data)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Message must be at least 10 characters long")
        self.assertEqual(InstructorMessage.objects.filter(instructor=self.instructor).count(), 0)

    def test_instructor_can_view_inbox_and_mark_read(self):
        """Instructor can view their inbox and mark messages as read."""
        msg = InstructorMessage.objects.create(
            instructor=self.instructor,
            sender_name="Alice Wonder",
            sender_email="alice@example.com",
            subject="Assignment 1 Help",
            message="Professor, I have a doubt regarding question 4.",
            is_read=False
        )

        self.client.login(username="prof_smith", password="securepassword123")
        inbox_url = reverse("instructor_messages")
        response = self.client.get(inbox_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Assignment 1 Help")
        self.assertContains(response, "Alice Wonder")

        # Mark as read
        post_response = self.client.post(inbox_url, {"mark_read": msg.message_id}, follow=True)
        self.assertEqual(post_response.status_code, 200)
        msg.refresh_from_db()
        self.assertTrue(msg.is_read)

    def test_instructor_quick_reply_in_page_option_1(self):
        """Instructor can send an in-page quick reply (Option 1) which emails the student and records reply."""
        mail.outbox = []
        msg = InstructorMessage.objects.create(
            instructor=self.instructor,
            course=self.course,
            sender_name="Alice Wonder",
            sender_email="alice@example.com",
            subject="Question about lectures",
            message="How many lecture videos are in this course?",
            is_read=False
        )

        self.client.login(username="prof_smith", password="securepassword123")
        inbox_url = reverse("instructor_messages")
        post_data = {
            "action": "send_reply",
            "message_id": msg.message_id,
            "reply_text": "Hello Alice, there are 25 video lessons across 6 modules.",
        }
        response = self.client.post(inbox_url, post_data, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Your reply was sent to Alice Wonder")

        msg.refresh_from_db()
        self.assertTrue(msg.is_replied)
        self.assertTrue(msg.is_read)
        self.assertIsNotNone(msg.replied_at)
        self.assertEqual(msg.reply_text, "Hello Alice, there are 25 video lessons across 6 modules.")

        # Verify email was dispatched to student
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["alice@example.com"])
        self.assertIn("Instructor Alan Smith replied to", mail.outbox[0].subject)
        self.assertIn("there are 25 video lessons", mail.outbox[0].body)

    def test_instructor_dedicated_reply_page_option_2(self):
        """Instructor can view dedicated reply page (Option 2) and submit their response."""
        mail.outbox = []
        msg = InstructorMessage.objects.create(
            instructor=self.instructor,
            course=self.course,
            sender_name="Alice Wonder",
            sender_email="alice@example.com",
            subject="Project guidelines",
            message="When is the final project proposal due?",
            is_read=False
        )

        self.client.login(username="prof_smith", password="securepassword123")
        reply_url = reverse("instructor_message_reply", args=[msg.message_id])

        # GET dedicated page
        get_response = self.client.get(reply_url)
        self.assertEqual(get_response.status_code, 200)
        self.assertContains(get_response, "Compose Reply to Alice Wonder")
        self.assertContains(get_response, "When is the final project proposal due?")

        # POST response
        post_response = self.client.post(
            reply_url,
            {"reply_text": "The proposal is due at the end of Week 4."},
            follow=True
        )
        self.assertEqual(post_response.status_code, 200)
        self.assertContains(post_response, "Your reply was sent to Alice Wonder")

        msg.refresh_from_db()
        self.assertTrue(msg.is_replied)
        self.assertEqual(msg.reply_text, "The proposal is due at the end of Week 4.")

        # Email sent
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["alice@example.com"])


class AdminDashboardRevenueAndFormattingTests(TestCase):
    """
    Validates that:
    1. Verified payments correctly aggregate into total revenue and paid count in admin dashboard and admin payments.
    2. Student total paid amount correctly includes verified payments.
    3. Status filter 'paid' in admin payments includes verified payments.
    4. Course list template renders the two-tier card footer with Add to Cart and View Details buttons.
    """

    def setUp(self):
        self.admin_user = User.objects.create_superuser(
            username="testadmin_rev",
            email="admin_rev@edulearn.test",
            password="adminpassword123"
        )
        UserProfile.objects.create(user=self.admin_user, role="admin")

        self.student_user = User.objects.create_user(
            username="student_rev",
            email="student_rev@edulearn.test",
            password="studentpassword123"
        )
        UserProfile.objects.create(user=self.student_user, role="student")
        self.student = Student.objects.create(
            first_name="Verified",
            last_name="Buyer",
            email="student_rev@edulearn.test"
        )

        self.instructor = Instructor.objects.create(
            first_name="Prof",
            last_name="Turing",
            email="turing@edulearn.test"
        )

        self.course = Course.objects.create(
            title="Full Stack Architecture",
            category="Web Development",
            price=Decimal("1500.00"),
            description="Comprehensive architecture course",
            instructor=self.instructor,
            is_active=True
        )

        # Create verified payment
        self.verified_payment = Payment.objects.create(
            student=self.student,
            razorpay_order_id="order_verified_999",
            razorpay_payment_id="pay_verified_999",
            amount=Decimal("1500.00"),
            status="verified"
        )

        # Create another created (pending) payment
        self.created_payment = Payment.objects.create(
            student=self.student,
            razorpay_order_id="order_pending_111",
            amount=Decimal("500.00"),
            status="created"
        )

    def test_admin_dashboard_includes_verified_revenue(self):
        self.client.login(username="testadmin_rev", password="adminpassword123")
        response = self.client.get(reverse("admin_dashboard"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["total_revenue"], Decimal("1500.00"))
        self.assertEqual(response.context["paid_payments_count"], 1)
        self.assertContains(response, "1500")

    def test_admin_payments_reconciliation_verified_revenue(self):
        self.client.login(username="testadmin_rev", password="adminpassword123")
        response = self.client.get(reverse("admin_payments"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["paid_volume"], Decimal("1500.00"))
        self.assertEqual(response.context["total_volume"], Decimal("2000.00"))
        self.assertEqual(response.context["paid_tx"], 1)
        self.assertEqual(response.context["total_tx"], 2)

        # Filter by paid
        paid_filter_resp = self.client.get(reverse("admin_payments") + "?status=paid")
        self.assertEqual(paid_filter_resp.status_code, 200)
        self.assertEqual(len(paid_filter_resp.context["payments"]), 1)
        self.assertEqual(paid_filter_resp.context["payments"][0].razorpay_order_id, "order_verified_999")

    def test_student_total_paid_amount_with_verified_status(self):
        self.student.refresh_from_db()
        self.assertEqual(self.student.total_paid_amount, Decimal("1500.00"))
        self.assertEqual(self.student.paid_total, Decimal("1500.00"))

        self.client.login(username="testadmin_rev", password="adminpassword123")
        response = self.client.get(reverse("admin_students"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "1500")

    def test_course_list_action_buttons_and_add_to_cart_rendered(self):
        self.client.login(username="student_rev", password="studentpassword123")
        response = self.client.get(reverse("course_list"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "course-card-price-row")
        self.assertContains(response, "course-card-actions")
        self.assertContains(response, "Add to Cart")
        self.assertContains(response, "View Details")








class EmailNotificationTests(TestCase):
    """
    Tests for the email notification system:
    - Payment confirmation email
    - Enrollment confirmation email
    - Course completion email
    - Email validation and error safety
    - Razorpay payment callback email dispatch
    - Admin enrollment completion email dispatch
    - Password reset OTP email verification
    """

    def setUp(self):
        mail.outbox.clear()

        # Admin user
        self.admin_user = User.objects.create_superuser(
            username="email_admin",
            email="admin@edulearn.test",
            password="adminpassword123"
        )
        UserProfile.objects.create(user=self.admin_user, role="admin")

        # Student user and Student record
        self.student_user = User.objects.create_user(
            username="email_student",
            email="student@edulearn.test",
            password="studentpassword123",
            first_name="Harsh",
            last_name="Patel"
        )
        UserProfile.objects.create(user=self.student_user, role="student")
        self.student = Student.objects.create(
            first_name="Harsh",
            last_name="Patel",
            email="student@edulearn.test"
        )

        # Instructor and Course
        self.instructor = Instructor.objects.create(
            first_name="Guido",
            last_name="Rossum",
            email="guido@edulearn.test",
            specialization="Python"
        )
        self.course = Course.objects.create(
            title="Advanced Django Architecture",
            description="Deep dive into Django internals",
            instructor=self.instructor,
            category="development",
            duration="10 Weeks",
            price=Decimal("1200.00"),
            is_active=True
        )

    def test_send_payment_confirmation_email_content_and_recipient(self):
        from core.email_utils import send_payment_confirmation_email
        payment = Payment.objects.create(
            student=self.student,
            razorpay_order_id="order_test_123456",
            razorpay_payment_id="pay_test_987654",
            amount=Decimal("1200.00"),
            status="verified"
        )

        success = send_payment_confirmation_email(self.student, payment, course=self.course)
        self.assertTrue(success)
        self.assertEqual(len(mail.outbox), 1)

        sent_mail = mail.outbox[0]
        self.assertIn("Payment Successful", sent_mail.subject)
        self.assertEqual(sent_mail.to, [self.student.email])
        self.assertIn("Harsh", sent_mail.body)
        self.assertIn("Advanced Django Architecture", sent_mail.body)
        self.assertIn("1200.00", sent_mail.body)
        self.assertIn("pay_test_987654", sent_mail.body)
        self.assertIn("order_test_123456", sent_mail.body)

    def test_send_enrollment_confirmation_email_content_and_recipient(self):
        from core.email_utils import send_enrollment_confirmation_email

        success = send_enrollment_confirmation_email(self.student, self.course)
        self.assertTrue(success)
        self.assertEqual(len(mail.outbox), 1)

        sent_mail = mail.outbox[0]
        self.assertIn("Enrollment Successful", sent_mail.subject)
        self.assertIn("Advanced Django Architecture", sent_mail.subject)
        self.assertEqual(sent_mail.to, [self.student.email])
        self.assertIn("Harsh", sent_mail.body)
        self.assertIn("Advanced Django Architecture", sent_mail.body)
        self.assertIn("dashboard", sent_mail.body.lower())

    def test_send_course_completion_email_content_and_recipient(self):
        from core.email_utils import send_course_completion_email

        success = send_course_completion_email(self.student, self.course)
        self.assertTrue(success)
        self.assertEqual(len(mail.outbox), 1)

        sent_mail = mail.outbox[0]
        self.assertIn("Congratulations! You Completed", sent_mail.subject)
        self.assertEqual(sent_mail.to, [self.student.email])
        self.assertIn("Harsh", sent_mail.body)
        self.assertIn("Advanced Django Architecture", sent_mail.body)
        self.assertIn("completed", sent_mail.body.lower())

    def test_email_validation_blocks_placeholder_recipient(self):
        from core.email_utils import send_payment_confirmation_email
        bad_student = Student(first_name="Ghost", email="YOUR_RECEIVING_EMAIL@gmail.com")
        payment = Payment(student=bad_student, razorpay_order_id="order_x", amount=Decimal("100.00"), status="verified")

        result = send_payment_confirmation_email(bad_student, payment, self.course)
        self.assertFalse(result)
        self.assertEqual(len(mail.outbox), 0)

    def test_email_validation_blocks_invalid_format(self):
        from core.email_utils import send_enrollment_confirmation_email
        bad_student = Student(first_name="Bad", email="not-an-email")

        result = send_enrollment_confirmation_email(bad_student, self.course)
        self.assertFalse(result)
        self.assertEqual(len(mail.outbox), 0)

    @patch("razorpay.Client")
    def test_payment_callback_triggers_payment_and_enrollment_emails(self, mock_razorpay_client):
        # Mock signature verification
        mock_instance = MagicMock()
        mock_instance.utility.verify_payment_signature.return_value = True
        mock_razorpay_client.return_value = mock_instance

        # Put course in student cart
        Cart.objects.create(student=self.student, course=self.course)

        # Create payment record
        order_id = "order_rzp_mock_111"
        payment = Payment.objects.create(
            student=self.student,
            razorpay_order_id=order_id,
            amount=Decimal("1200.00"),
            status="created"
        )

        self.client.login(username="email_student", password="studentpassword123")
        response = self.client.post(reverse("payment_callback"), {
            "razorpay_order_id": order_id,
            "razorpay_payment_id": "pay_rzp_mock_222",
            "razorpay_signature": "mock_valid_signature",
        })

        self.assertEqual(response.status_code, 302)
        payment.refresh_from_db()
        self.assertEqual(payment.status, "verified")
        self.assertEqual(payment.razorpay_payment_id, "pay_rzp_mock_222")

        # Cart should be cleared and Enrollment created
        self.assertFalse(Cart.objects.filter(student=self.student).exists())
        self.assertTrue(Enrollment.objects.filter(student=self.student, course=self.course, status="active").exists())

        # Emails sent: 1 payment confirmation + 1 enrollment confirmation
        self.assertEqual(len(mail.outbox), 2)
        recipients = [m.to[0] for m in mail.outbox]
        self.assertEqual(recipients, [self.student.email, self.student.email])

        subjects = [m.subject for m in mail.outbox]
        self.assertTrue(any("Payment Successful" in s for s in subjects))
        self.assertTrue(any("Enrollment Successful" in s for s in subjects))

    def test_admin_update_enrollment_status_to_completed_triggers_email(self):
        enrollment = Enrollment.objects.create(
            student=self.student,
            course=self.course,
            status="active"
        )

        self.client.login(username="email_admin", password="adminpassword123")
        response = self.client.get(reverse("admin_enrollment_update_status", args=[enrollment.enrollment_id, "completed"]))
        self.assertEqual(response.status_code, 302)

        enrollment.refresh_from_db()
        self.assertEqual(enrollment.status, "completed")

        # Course completion email sent
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [self.student.email])
        self.assertIn("Congratulations! You Completed", mail.outbox[0].subject)

    def test_password_reset_otp_email_works_without_regression(self):
        response = self.client.post(reverse("forgot_password"), {
            "email": self.student_user.email
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("verify_otp"))

        # Check OTP email in outbox
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [self.student_user.email])
        self.assertIn("Password Reset Verification Code", mail.outbox[0].subject)



class StudentDashboardSentMessagesTests(TestCase):
    """
    Tests for Displaying Sent Messages in Student Dashboard Tab:
    - Verifies sent messages tab appears on dashboard for authenticated student.
    - Verifies sent message details (instructor, course, subject, message body, date).
    - Verifies reply details appear when instructor has replied.
    - Verifies status badge ('Awaiting Reply' vs 'Replied').
    - Verifies message isolation between different students.
    - Verifies tab navigation query parameter (?tab=messages vs ?tab=courses).
    """

    def setUp(self):
        self.client = Client()

        # Student 1
        self.student_user1 = User.objects.create_user(
            username="student_dash1",
            email="student1@edulearn.test",
            password="testpassword123",
            first_name="Alice",
            last_name="Johnson"
        )
        UserProfile.objects.create(user=self.student_user1, role="student")
        self.student1 = Student.objects.create(
            first_name="Alice",
            last_name="Johnson",
            email="student1@edulearn.test"
        )

        # Student 2
        self.student_user2 = User.objects.create_user(
            username="student_dash2",
            email="student2@edulearn.test",
            password="testpassword123",
            first_name="Bob",
            last_name="Smith"
        )
        UserProfile.objects.create(user=self.student_user2, role="student")
        self.student2 = Student.objects.create(
            first_name="Bob",
            last_name="Smith",
            email="student2@edulearn.test"
        )

        # Instructor & Course
        self.instructor = Instructor.objects.create(
            first_name="Ada",
            last_name="Lovelace",
            email="ada@edulearn.test",
            specialization="Computer Science"
        )
        self.course = Course.objects.create(
            title="Algorithm Design & Analysis",
            description="Foundational algorithmic concepts",
            instructor=self.instructor,
            category="development",
            duration="8 Weeks",
            price=Decimal("1500.00"),
            is_active=True
        )

        # Inquiry 1 from Student 1 (Pending reply)
        self.msg_pending = InstructorMessage.objects.create(
            instructor=self.instructor,
            course=self.course,
            sender_user=self.student_user1,
            sender_name="Alice Johnson",
            sender_email="student1@edulearn.test",
            subject="Question regarding Week 2 greedy algorithms",
            message="Could you provide more context on the interval scheduling proof?",
            reply_text=""
        )

        # Inquiry 2 from Student 1 (Replied)
        self.msg_replied = InstructorMessage.objects.create(
            instructor=self.instructor,
            course=self.course,
            sender_user=self.student_user1,
            sender_name="Alice Johnson",
            sender_email="student1@edulearn.test",
            subject="Prerequisites for Advanced Dynamic Programming",
            message="Is graph theory required before taking the dynamic programming module?",
            reply_text="Basic graph traversal is sufficient! You can review BFS/DFS first.",
            replied_at=timezone.now()
        )

        # Inquiry 3 from Student 2 (Should NOT be visible to Student 1)
        self.msg_student2 = InstructorMessage.objects.create(
            instructor=self.instructor,
            course=self.course,
            sender_user=self.student_user2,
            sender_name="Bob Smith",
            sender_email="student2@edulearn.test",
            subject="Private Bob Question",
            message="This is a private question from Bob.",
            reply_text=""
        )

    def test_student_dashboard_displays_sent_messages_tab_and_counts(self):
        self.client.login(username="student_dash1", password="testpassword123")
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(response.status_code, 200)

        # Context contains sent messages and counts
        self.assertIn("sent_messages", response.context)
        self.assertEqual(response.context["sent_messages_count"], 2)
        self.assertEqual(response.context["replied_messages_count"], 1)

        # Tab button rendered
        self.assertContains(response, "Sent Inquiries")
        self.assertContains(response, 'id="tab-btn-messages"')
        self.assertContains(response, 'id="tab-content-messages"')

    def test_student_dashboard_displays_message_details_and_reply(self):
        self.client.login(username="student_dash1", password="testpassword123")
        response = self.client.get(reverse("dashboard") + "?tab=messages")
        self.assertEqual(response.status_code, 200)

        # Student 1's messages appear
        self.assertContains(response, "Question regarding Week 2 greedy algorithms")
        self.assertContains(response, "Could you provide more context on the interval scheduling proof?")
        self.assertContains(response, "Delivered (Unread)")

        # Replied message and instructor reply appear
        self.assertContains(response, "Prerequisites for Advanced Dynamic Programming")
        self.assertContains(response, "Basic graph traversal is sufficient! You can review BFS/DFS first.")
        self.assertContains(response, "Replied")
        self.assertContains(response, "Ada Lovelace")

    def test_student_does_not_see_other_students_messages(self):
        self.client.login(username="student_dash1", password="testpassword123")
        response = self.client.get(reverse("dashboard") + "?tab=messages")
        self.assertEqual(response.status_code, 200)

        # Bob's private message is not present in Alice's dashboard
        self.assertNotContains(response, "Private Bob Question")
        self.assertNotContains(response, "This is a private question from Bob.")

    def test_student_empty_state_when_no_messages_sent(self):
        # Create a new student with no messages
        new_user = User.objects.create_user(
            username="empty_student",
            email="empty@edulearn.test",
            password="testpassword123"
        )
        UserProfile.objects.create(user=new_user, role="student")
        Student.objects.create(first_name="Empty", last_name="Student", email="empty@edulearn.test")

        self.client.login(username="empty_student", password="testpassword123")
        response = self.client.get(reverse("dashboard") + "?tab=messages")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["sent_messages_count"], 0)
        self.assertContains(response, "No Sent Inquiries Yet")

    def test_student_dashboard_read_by_instructor_badge(self):
        # Mark pending message as read by instructor without reply
        self.msg_pending.is_read = True
        self.msg_pending.save(update_fields=["is_read"])

        self.client.login(username="student_dash1", password="testpassword123")
        response = self.client.get(reverse("dashboard") + "?tab=messages")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Read by Instructor")
        self.assertContains(response, "has opened and read your message")

    def test_instructor_opening_reply_view_marks_message_as_read(self):
        self.assertFalse(self.msg_pending.is_read)
        self.client.login(username="testinstructor", password="testpassword123")
        # Instructor user Ada
        self.instructor_user = User.objects.create_user(username="ada_user", email="ada@edulearn.test", password="adapassword")
        UserProfile.objects.create(user=self.instructor_user, role="instructor")
        self.client.login(username="ada_user", password="adapassword")

        resp = self.client.get(reverse("instructor_message_reply", args=[self.msg_pending.message_id]))
        self.assertEqual(resp.status_code, 200)
        self.msg_pending.refresh_from_db()
        self.assertTrue(self.msg_pending.is_read)



class InstructorProfileTests(TestCase):
    """
    Tests for Instructor Profile Page, Edit Form, and Smart Dispatcher:
    - Verifies /instructor/profile/ displays faculty credentials, metrics, and courses.
    - Verifies /instructor/profile/edit/ GET renders InstructorProfileForm.
    - Verifies /instructor/profile/edit/ POST updates Instructor and syncs auth.User.
    - Verifies smart /profile/ dispatcher routes instructors to instructor_profile and students to student_profile.
    - Verifies duplicate email validation prevents collisions.
    """

    def setUp(self):
        self.client = Client()

        # Instructor User & Profile
        self.inst_user = User.objects.create_user(
            username="sapna_inst",
            email="sapna@edulearn.test",
            password="testpassword123",
            first_name="Sapna",
            last_name="Adroja"
        )
        UserProfile.objects.create(user=self.inst_user, role="instructor")
        self.instructor = Instructor.objects.create(
            first_name="Sapna",
            last_name="Adroja",
            email="sapna@edulearn.test",
            phone="+91 9988776655",
            specialization="Digital Marketing",
            bio="Seasoned digital marketing consultant with 10+ years experience."
        )

        # Student User & Profile
        self.stud_user = User.objects.create_user(
            username="test_stud",
            email="stud@edulearn.test",
            password="testpassword123",
            first_name="Test",
            last_name="Learner"
        )
        UserProfile.objects.create(user=self.stud_user, role="student")
        self.student = Student.objects.create(
            first_name="Test",
            last_name="Learner",
            email="stud@edulearn.test"
        )

        # Course authored by Sapna
        self.course = Course.objects.create(
            title="Digital Marketing Fundamentals",
            description="Comprehensive SEO, SEM, and Social Media Marketing",
            instructor=self.instructor,
            category="business",
            duration="6 Weeks",
            price=Decimal("999.00"),
            is_active=True
        )

    def test_instructor_profile_view_renders_details_and_courses(self):
        self.client.login(username="sapna_inst", password="testpassword123")
        response = self.client.get(reverse("instructor_profile"))
        self.assertEqual(response.status_code, 200)

        self.assertContains(response, "Sapna Adroja")
        self.assertContains(response, "Digital Marketing")
        self.assertContains(response, "sapna@edulearn.test")
        self.assertContains(response, "+91 9988776655")
        self.assertContains(response, "Seasoned digital marketing consultant")
        self.assertContains(response, "Digital Marketing Fundamentals")
        self.assertContains(response, "Edit Profile")

    def test_instructor_profile_edit_view_get(self):
        self.client.login(username="sapna_inst", password="testpassword123")
        response = self.client.get(reverse("instructor_profile_edit"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Edit Faculty Profile")
        self.assertContains(response, 'name="specialization"')
        self.assertContains(response, "Sapna")

    def test_instructor_profile_edit_view_post_updates_and_syncs_user(self):
        self.client.login(username="sapna_inst", password="testpassword123")
        response = self.client.post(reverse("instructor_profile_edit"), {
            "first_name": "Sapna",
            "last_name": "Patel",
            "email": "sapna.new@edulearn.test",
            "phone": "+91 1122334455",
            "specialization": "Growth Marketing & SEO",
            "bio": "Updated bio with deep knowledge of search engines."
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("instructor_profile"))

        # Verify Instructor model updated
        self.instructor.refresh_from_db()
        self.assertEqual(self.instructor.last_name, "Patel")
        self.assertEqual(self.instructor.email, "sapna.new@edulearn.test")
        self.assertEqual(self.instructor.phone, "+91 1122334455")
        self.assertEqual(self.instructor.specialization, "Growth Marketing & SEO")
        self.assertEqual(self.instructor.bio, "Updated bio with deep knowledge of search engines.")

        # Verify User model synchronized
        self.inst_user.refresh_from_db()
        self.assertEqual(self.inst_user.last_name, "Patel")
        self.assertEqual(self.inst_user.email, "sapna.new@edulearn.test")

    def test_smart_profile_dispatcher(self):
        # 1. Instructor visiting /profile/ redirects to instructor_profile
        self.client.login(username="sapna_inst", password="testpassword123")
        resp_inst = self.client.get(reverse("profile"))
        self.assertEqual(resp_inst.status_code, 302)
        self.assertEqual(resp_inst.url, reverse("instructor_profile"))

        # 2. Student visiting /profile/ redirects to student_profile
        self.client.login(username="test_stud", password="testpassword123")
        resp_stud = self.client.get(reverse("profile"))
        self.assertEqual(resp_stud.status_code, 302)
        self.assertEqual(resp_stud.url, reverse("student_profile"))

    def test_instructor_profile_edit_prevents_duplicate_email(self):
        self.client.login(username="sapna_inst", password="testpassword123")
        # Try to use student's email
        response = self.client.post(reverse("instructor_profile_edit"), {
            "first_name": "Sapna",
            "last_name": "Adroja",
            "email": "stud@edulearn.test",
            "specialization": "Digital Marketing",
            "phone": "+91 9988776655"
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "This email is already associated with another account")
    def test_instructor_can_upload_valid_profile_picture(self):
        import io
        from PIL import Image

        self.client.login(username="sapna_inst", password="testpassword123")

        img_byte_arr = io.BytesIO()
        img = Image.new("RGB", (120, 120), color="blue")
        img.save(img_byte_arr, format="PNG")
        uploaded_image = SimpleUploadedFile(
            name="sapna_avatar.png",
            content=img_byte_arr.getvalue(),
            content_type="image/png"
        )

        update_data = {
            "first_name": "Sapna",
            "last_name": "Adroja",
            "email": "sapna@edulearn.test",
            "phone": "+91 9988776655",
            "specialization": "Digital Marketing",
            "bio": "Marketing expert with uploaded photo.",
            "profile_picture": uploaded_image,
        }

        response = self.client.post(reverse("instructor_profile_edit"), update_data, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Your instructor profile has been updated successfully!")

        self.instructor.refresh_from_db()
        self.assertTrue(bool(self.instructor.profile_picture))
        self.assertIn("profile_pics/", self.instructor.profile_picture.name)

        # Profile page should render image
        profile_response = self.client.get(reverse("instructor_profile"))
        self.assertContains(profile_response, self.instructor.profile_picture.url)

        # Course detail page should also render the instructor's photo and bio
        course_response = self.client.get(reverse("course_detail", args=[self.course.course_id]))
        self.assertContains(course_response, self.instructor.profile_picture.url)
        self.assertContains(course_response, "Marketing expert with uploaded photo.")

        # Clean up uploaded file
        if self.instructor.profile_picture:
            self.instructor.profile_picture.delete(save=False)

    def test_instructor_profile_picture_invalid_file_rejected(self):
        self.client.login(username="sapna_inst", password="testpassword123")

        invalid_file = SimpleUploadedFile(
            name="bad_avatar.txt",
            content=b"Invalid content",
            content_type="text/plain"
        )

        response = self.client.post(reverse("instructor_profile_edit"), {
            "first_name": "Sapna",
            "last_name": "Adroja",
            "email": "sapna@edulearn.test",
            "phone": "+91 9988776655",
            "specialization": "Digital Marketing",
            "bio": "Bio content",
            "profile_picture": invalid_file,
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "The uploaded file is not a valid image")

    def test_instructor_can_clear_profile_picture(self):
        import io
        from PIL import Image

        self.client.login(username="sapna_inst", password="testpassword123")

        img_byte_arr = io.BytesIO()
        img = Image.new("RGB", (80, 80), color="purple")
        img.save(img_byte_arr, format="PNG")
        uploaded_image = SimpleUploadedFile(
            name="initial_instructor.png",
            content=img_byte_arr.getvalue(),
            content_type="image/png"
        )

        self.instructor.profile_picture = uploaded_image
        self.instructor.save()
        self.assertTrue(bool(self.instructor.profile_picture))

        response = self.client.post(reverse("instructor_profile_edit"), {
            "first_name": "Sapna",
            "last_name": "Adroja",
            "email": "sapna@edulearn.test",
            "phone": "+91 9988776655",
            "specialization": "Digital Marketing",
            "bio": "Bio after removing picture",
            "clear_profile_picture": "on",
        }, follow=True)
        self.assertEqual(response.status_code, 200)

        self.instructor.refresh_from_db()
        self.assertFalse(bool(self.instructor.profile_picture))


class VisualAnalyticsChartTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.admin_user = User.objects.create_superuser(
            username="admin_chart_test",
            email="admin_chart@edulearn.test",
            password="adminpassword123"
        )
        UserProfile.objects.create(user=self.admin_user, role="admin")

        self.inst_user = User.objects.create_user(
            username="inst_chart_user",
            email="inst_chart@edulearn.test",
            password="testpassword123"
        )
        UserProfile.objects.create(user=self.inst_user, role="instructor")
        self.instructor = Instructor.objects.create(
            first_name="Chart",
            last_name="Instructor",
            email="inst_chart@edulearn.test",
            specialization="Data Science"
        )

        self.course = Course.objects.create(
            title="Data Visualization with Chart.js",
            description="Interactive charting course",
            instructor=self.instructor,
            category="data_science",
            price=Decimal("199.00"),
            duration="4 Hours",
            is_active=True
        )

        self.quiz = CourseContent.objects.create(
            course=self.course,
            title="Chart.js Basics Quiz",
            content_type="quiz",
            order=1
        )

    def test_admin_dashboard_charts_rendered(self):
        self.client.login(username="admin_chart_test", password="adminpassword123")
        response = self.client.get(reverse("admin_dashboard"))
        self.assertEqual(response.status_code, 200)

        # Context keys present
        self.assertIn("chart_monthly_labels", response.context)
        self.assertIn("chart_monthly_enrollments", response.context)
        self.assertIn("chart_monthly_revenue", response.context)
        self.assertIn("chart_cat_labels", response.context)
        self.assertIn("chart_cat_data", response.context)
        self.assertIn("chart_status_labels", response.context)
        self.assertIn("chart_top_courses_labels", response.context)

        # HTML canvas elements and Chart.js library present
        self.assertContains(response, 'id="enrollmentRevenueChart"')
        self.assertContains(response, 'id="categoryDistributionChart"')
        self.assertContains(response, 'id="enrollmentStatusChart"')
        self.assertContains(response, 'id="topCoursesChart"')
        self.assertContains(response, "chart.umd.min.js")

    def test_instructor_courses_charts_rendered(self):
        self.client.login(username="inst_chart_user", password="testpassword123")
        response = self.client.get(reverse("instructor_courses"))
        self.assertEqual(response.status_code, 200)

        self.assertIn("chart_course_labels", response.context)
        self.assertIn("chart_curriculum_labels", response.context)
        self.assertContains(response, 'id="instructorEnrollmentsChart"')
        self.assertContains(response, 'id="instructorCurriculumChart"')
        self.assertContains(response, "chart.umd.min.js")



class RecentActivityAndStudentMessagesTests(TestCase):
    def setUp(self):
        self.client = Client()

        self.admin_user = User.objects.create_superuser(
            username="activity_admin",
            email="act_admin@edulearn.test",
            password="adminpassword123"
        )
        UserProfile.objects.create(user=self.admin_user, role="admin")

        self.inst_user = User.objects.create_user(
            username="activity_inst",
            email="act_inst@edulearn.test",
            password="password123"
        )
        UserProfile.objects.create(user=self.inst_user, role="instructor")
        self.instructor = Instructor.objects.create(
            first_name="Alan",
            last_name="Turing",
            email="act_inst@edulearn.test",
            specialization="Cryptography"
        )

        self.student_user = User.objects.create_user(
            username="activity_stud",
            email="act_stud@edulearn.test",
            password="password123",
            first_name="Joan",
            last_name="Clarke"
        )
        UserProfile.objects.create(user=self.student_user, role="student")
        self.student = Student.objects.create(
            first_name="Joan",
            last_name="Clarke",
            email="act_stud@edulearn.test"
        )

        self.course = Course.objects.create(
            title="Enigma Codebreaking",
            instructor=self.instructor,
            category="programming",
            price=Decimal("299.00"),
            duration="8 weeks",
            is_active=True
        )

        self.enrollment = Enrollment.objects.create(
            student=self.student,
            course=self.course,
            status="active"
        )

        self.message = InstructorMessage.objects.create(
            instructor=self.instructor,
            sender_user=self.student_user,
            sender_name="Joan Clarke",
            sender_email="act_stud@edulearn.test",
            subject="Question regarding lecture 3",
            message="Could you explain rotor configuration details?",
            course=self.course,
            is_read=False
        )

    def test_instructor_dashboard_recent_activity_and_messages(self):
        self.client.login(username="activity_inst", password="password123")
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(response.status_code, 200)

        self.assertIn("instructor_recent_activity", response.context)
        self.assertIn("instructor_recent_messages", response.context)
        self.assertEqual(len(response.context["instructor_recent_activity"]), 1)
        self.assertEqual(len(response.context["instructor_recent_messages"]), 1)
        self.assertContains(response, "Recent Student Activity")
        self.assertContains(response, "Recent Messages from Students")
        self.assertContains(response, "Joan Clarke")
        self.assertContains(response, "Enigma Codebreaking")
        self.assertContains(response, "Question regarding lecture 3")

    def test_instructor_courses_recent_activity_and_messages(self):
        self.client.login(username="activity_inst", password="password123")
        response = self.client.get(reverse("instructor_courses"))
        self.assertEqual(response.status_code, 200)

        self.assertIn("recent_student_activity", response.context)
        self.assertIn("recent_student_messages", response.context)
        self.assertEqual(len(response.context["recent_student_activity"]), 1)
        self.assertEqual(len(response.context["recent_student_messages"]), 1)
        self.assertContains(response, "Recent Student Activity")
        self.assertContains(response, "Recent Messages from Students")
        self.assertContains(response, "Joan Clarke")
        self.assertContains(response, "Enigma Codebreaking")

    def test_admin_dashboard_recent_student_messages(self):
        self.client.login(username="activity_admin", password="adminpassword123")
        response = self.client.get(reverse("admin_dashboard"))
        self.assertEqual(response.status_code, 200)

        self.assertIn("recent_student_messages", response.context)
        self.assertEqual(len(response.context["recent_student_messages"]), 1)
        self.assertContains(response, "Recent Messages & Inquiries from Students")
        self.assertContains(response, "Joan Clarke")
        self.assertContains(response, "Alan Turing")
        self.assertContains(response, "Question regarding lecture 3")

    def test_student_dashboard_learning_activity(self):
        self.client.login(username="activity_stud", password="password123")
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(response.status_code, 200)

        self.assertIn("student_recent_activity", response.context)
        self.assertEqual(len(response.context["student_recent_activity"]), 1)
        self.assertContains(response, "Enigma Codebreaking")



class QuizAndQuestionModelTests(TestCase):
    def setUp(self):
        self.instructor = Instructor.objects.create(
            first_name="Guido",
            last_name="van Rossum",
            email="guido@python.org",
            specialization="Python Core"
        )
        self.course = Course.objects.create(
            title="Python Mastery 2026",
            category="programming",
            price=Decimal("499.00"),
            description="Master modern Python programming.",
            duration="8 weeks",
            instructor=self.instructor,
            is_active=True
        )
        self.quiz = Quiz.objects.create(
            course=self.course,
            title="Variables & Data Types Quiz",
            description="Test your understanding of basic Python types.",
            pass_percentage=70,
            time_limit_minutes=20,
            max_attempts=3,
            is_active=True
        )
        self.q1 = Question.objects.create(
            quiz=self.quiz,
            question_text="Which of the following is an immutable data type in Python?",
            question_type="multiple_choice",
            option_a="list",
            option_b="tuple",
            option_c="dict",
            option_d="set",
            correct_answer="B",
            explanation="Tuples are immutable sequences in Python.",
            marks=2,
            order=1
        )
        self.q2 = Question.objects.create(
            quiz=self.quiz,
            question_text="Python supports multiple inheritance.",
            question_type="true_false",
            option_a="True",
            option_b="False",
            correct_answer="True",
            explanation="Python allows classes to inherit from multiple parent classes.",
            marks=1,
            order=2
        )

    def test_quiz_properties_and_string_representation(self):
        self.assertEqual(str(self.quiz), "Python Mastery 2026 - Variables & Data Types Quiz")
        self.assertEqual(self.quiz.course, self.course)
        self.assertEqual(self.quiz.pass_percentage, 70)
        self.assertEqual(self.quiz.time_limit_minutes, 20)
        self.assertEqual(self.quiz.total_questions, 2)
        self.assertEqual(self.quiz.total_marks, 3)

    def test_question_properties_and_string_representation(self):
        self.assertIn("Q1: Which of the following is an immutable", str(self.q1))
        self.assertEqual(self.q1.course, self.course)
        self.assertEqual(self.q1.correct_answer, "B")
        self.assertEqual(self.q1.marks, 2)
        self.assertEqual(self.q2.order, 2)
        self.assertEqual(self.q2.marks, 1)

    def test_cascade_delete_quiz_deletes_questions(self):
        question_id = self.q1.question_id
        self.quiz.delete()
        self.assertFalse(Question.objects.filter(question_id=question_id).exists())

    def test_cascade_delete_course_deletes_quizzes_and_questions(self):
        quiz_id = self.quiz.quiz_id
        question_id = self.q2.question_id
        self.course.delete()
        self.assertFalse(Quiz.objects.filter(quiz_id=quiz_id).exists())
        self.assertFalse(Question.objects.filter(question_id=question_id).exists())

    def test_quiz_and_question_forms_valid(self):
        quiz_form_data = {
            "title": "Control Flow Quiz",
            "course": self.course.course_id,
            "description": "If-else and loop mechanics",
            "pass_percentage": 75,
            "time_limit_minutes": 15,
            "max_attempts": 2,
            "is_active": True,
        }
        quiz_form = QuizForm(data=quiz_form_data)
        self.assertTrue(quiz_form.is_valid())
        new_quiz = quiz_form.save()
        self.assertEqual(new_quiz.title, "Control Flow Quiz")

        question_form_data = {
            "question_text": "What keyword is used for functions?",
            "question_type": "multiple_choice",
            "option_a": "func",
            "option_b": "def",
            "option_c": "function",
            "option_d": "define",
            "correct_answer": "B",
            "marks": 1,
            "order": 1,
        }
        question_form = QuestionForm(data=question_form_data)
        self.assertTrue(question_form.is_valid())
        new_q = question_form.save(commit=False)
        new_q.quiz = new_quiz
        new_q.save()
        self.assertEqual(new_q.correct_answer, "B")
        self.assertEqual(new_quiz.total_questions, 1)

    def test_admin_quiz_and_question_changelist_accessible(self):
        admin_user = User.objects.create_superuser(
            username="quiz_superadmin",
            email="quiz_admin@edulearn.test",
            password="adminpassword123"
        )
        self.client.login(username="quiz_superadmin", password="adminpassword123")

        quiz_admin_url = reverse("admin:core_quiz_changelist")
        resp_quiz = self.client.get(quiz_admin_url)
        self.assertEqual(resp_quiz.status_code, 200)
        self.assertContains(resp_quiz, "Variables &amp; Data Types Quiz")

        question_admin_url = reverse("admin:core_question_changelist")
        resp_q = self.client.get(question_admin_url)
        self.assertEqual(resp_q.status_code, 200)
        self.assertContains(resp_q, "Which of the following is an immutable")



class QuizAttemptFlowTests(TestCase):
    def setUp(self):
        self.client = Client()

        self.instructor_user = User.objects.create_user(
            username="quiz_instructor",
            email="quiz_inst@edulearn.test",
            password="testpassword123"
        )
        UserProfile.objects.create(user=self.instructor_user, role="instructor")
        self.instructor = Instructor.objects.create(
            first_name="Ada",
            last_name="Lovelace",
            email="quiz_inst@edulearn.test"
        )

        self.student_user = User.objects.create_user(
            username="quiz_student",
            email="quiz_stud@edulearn.test",
            password="testpassword123",
            first_name="Alan",
            last_name="Turing"
        )
        UserProfile.objects.create(user=self.student_user, role="student")
        self.student = Student.objects.create(
            first_name="Alan",
            last_name="Turing",
            email="quiz_stud@edulearn.test"
        )

        self.course = Course.objects.create(
            title="Computational Logic & Architecture",
            category="programming",
            price=Decimal("1500.00"),
            description="Deep dive into binary systems and CPU design.",
            duration="10 weeks",
            instructor=self.instructor,
            is_active=True
        )

        self.content_quiz = CourseContent.objects.create(
            course=self.course,
            title="Logic Gates & Boolean Algebra Quiz",
            content_type="quiz",
            is_free_preview=True,
            order=1
        )

        self.quiz = Quiz.objects.create(
            course=self.course,
            title="Logic Gates & Boolean Algebra Quiz",
            content=self.content_quiz,
            description="Test your understanding of logic gates and truth tables.",
            pass_percentage=60,
            time_limit_minutes=15,
            max_attempts=3,
            is_active=True
        )

        self.q1 = Question.objects.create(
            quiz=self.quiz,
            question_text="Which logic gate outputs 1 only when all inputs are 1?",
            question_type="multiple_choice",
            option_a="OR gate",
            option_b="AND gate",
            option_c="NOT gate",
            option_d="XOR gate",
            correct_answer="B",
            marks=1,
            order=1
        )

        self.q2 = Question.objects.create(
            quiz=self.quiz,
            question_text="A NOT gate is also known as an inverter.",
            question_type="true_false",
            option_a="True",
            option_b="False",
            correct_answer="True",
            marks=1,
            order=2
        )

    def test_course_detail_shows_attempt_quiz_button(self):
        self.client.login(username="quiz_student", password="testpassword123")
        response = self.client.get(reverse("course_detail", args=[self.course.course_id]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Attempt Quiz")
        self.assertContains(response, reverse("content_quiz_dispatch", args=[self.content_quiz.content_id]))

    def test_content_quiz_dispatch_redirects_to_quiz_attempt(self):
        self.client.login(username="quiz_student", password="testpassword123")
        response = self.client.get(reverse("content_quiz_dispatch", args=[self.content_quiz.content_id]))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("quiz_attempt", args=[self.quiz.quiz_id]))

    def test_quiz_attempt_view_get(self):
        self.client.login(username="quiz_student", password="testpassword123")
        response = self.client.get(reverse("quiz_attempt", args=[self.quiz.quiz_id]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Logic Gates &amp; Boolean Algebra Quiz")
        self.assertContains(response, "Which logic gate outputs 1 only when all inputs are 1?")
        self.assertContains(response, "A NOT gate is also known as an inverter.")
        self.assertContains(response, "Submit Quiz")

    def test_quiz_attempt_submission_correct_scoring(self):
        self.client.login(username="quiz_student", password="testpassword123")
        post_data = {
            f"question_{self.q1.question_id}": "B",     # Correct (+1)
            f"question_{self.q2.question_id}": "True",  # Correct (+1)
            "time_spent_seconds": "45",
        }
        response = self.client.post(reverse("quiz_attempt", args=[self.quiz.quiz_id]), post_data)
        self.assertEqual(response.status_code, 302)

        attempt = QuizAttempt.objects.filter(quiz=self.quiz, student=self.student).first()
        self.assertIsNotNone(attempt)
        self.assertEqual(attempt.score, Decimal("2.00"))
        self.assertEqual(attempt.total_marks, Decimal("2.00"))
        self.assertEqual(attempt.percentage, Decimal("100.00"))
        self.assertTrue(attempt.passed)
        self.assertEqual(attempt.time_spent_seconds, 45)

        # Follow redirect to quiz result review
        result_response = self.client.get(response.url)
        self.assertEqual(result_response.status_code, 200)
        self.assertContains(result_response, "100%")
        self.assertContains(result_response, "Passed Assessment")
        self.assertContains(result_response, "2 / 2")

    def test_quiz_attempt_submission_failed_scoring(self):
        self.client.login(username="quiz_student", password="testpassword123")
        post_data = {
            f"question_{self.q1.question_id}": "A",      # Incorrect (0)
            f"question_{self.q2.question_id}": "False",  # Incorrect (0)
            "time_spent_seconds": "30",
        }
        response = self.client.post(reverse("quiz_attempt", args=[self.quiz.quiz_id]), post_data)
        self.assertEqual(response.status_code, 302)

        attempt = QuizAttempt.objects.filter(quiz=self.quiz, student=self.student).first()
        self.assertIsNotNone(attempt)
        self.assertEqual(attempt.score, Decimal("0.00"))
        self.assertEqual(attempt.percentage, Decimal("0.00"))
        self.assertFalse(attempt.passed)

        result_response = self.client.get(response.url)
        self.assertEqual(result_response.status_code, 200)
        self.assertContains(result_response, "Did Not Pass")
        self.assertContains(result_response, "0%")



class InstructorQuestionManagementTests(TestCase):
    """
    Comprehensive tests ensuring instructors can manage quizzes,
    add questions with choices (Option A, B, C, D) and answer keys,
    edit, and delete questions with strict ownership checks.
    """
    def setUp(self):
        # Primary Instructor
        self.instructor_user = User.objects.create_user(
            username="prof_alan",
            email="alan@cambridge.edu",
            password="securepassword123",
            first_name="Alan",
            last_name="Turing"
        )
        UserProfile.objects.create(user=self.instructor_user, role="instructor")
        self.instructor = Instructor.objects.create(
            first_name="Alan",
            last_name="Turing",
            email="alan@cambridge.edu",
            specialization="Computer Science & Logic"
        )

        # Course owned by Primary Instructor
        self.course = Course.objects.create(
            title="Foundations of Computer Science",
            instructor=self.instructor,
            category="computerscience",
            price=Decimal("1999.00"),
            duration="30 Hours",
            is_active=True
        )

        # Quiz in Primary Instructor's Course
        self.quiz = Quiz.objects.create(
            course=self.course,
            title="Turing Machines & Computability",
            description="Assessment covering automata theory.",
            pass_percentage=70,
            time_limit_minutes=20,
            max_attempts=3,
            is_active=True
        )

        # Secondary (Other) Instructor
        self.other_user = User.objects.create_user(
            username="prof_ada",
            email="ada@lovelace.org",
            password="securepassword123",
            first_name="Ada",
            last_name="Lovelace"
        )
        UserProfile.objects.create(user=self.other_user, role="instructor")
        self.other_instructor = Instructor.objects.create(
            first_name="Ada",
            last_name="Lovelace",
            email="ada@lovelace.org",
            specialization="Analytical Engines"
        )
        self.other_course = Course.objects.create(
            title="Analytical Engine Programming",
            instructor=self.other_instructor,
            category="computerscience",
            price=Decimal("1500.00"),
            is_active=True
        )

        # Student user
        self.student_user = User.objects.create_user(
            username="student_user",
            email="student@edulearn.test",
            password="securepassword123"
        )
        UserProfile.objects.create(user=self.student_user, role="student")

    def test_instructor_course_quizzes_view(self):
        self.client.login(username="prof_alan", password="securepassword123")
        response = self.client.get(reverse("instructor_course_quizzes", args=[self.course.course_id]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Foundations of Computer Science")
        self.assertContains(response, "Turing Machines &amp; Computability")

    def test_instructor_quiz_create(self):
        self.client.login(username="prof_alan", password="securepassword123")
        post_data = {
            "title": "Halting Problem Quiz",
            "description": "Short quiz on decidability and reduction.",
            "pass_percentage": "75",
            "time_limit_minutes": "15",
            "max_attempts": "2",
            "is_active": "on",
        }
        response = self.client.post(
            reverse("instructor_quiz_create", args=[self.course.course_id]),
            post_data
        )
        new_quiz = Quiz.objects.filter(title="Halting Problem Quiz", course=self.course).first()
        self.assertIsNotNone(new_quiz)
        self.assertEqual(new_quiz.pass_percentage, 75)
        self.assertRedirects(response, reverse("instructor_quiz_questions", args=[new_quiz.quiz_id]))

    def test_instructor_quiz_questions_view(self):
        self.client.login(username="prof_alan", password="securepassword123")
        response = self.client.get(reverse("instructor_quiz_questions", args=[self.quiz.quiz_id]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Turing Machines &amp; Computability")
        self.assertContains(response, "No Questions Added Yet")

    def test_instructor_can_add_multiple_choice_question(self):
        self.client.login(username="prof_alan", password="securepassword123")
        post_data = {
            "question_text": "What is the computational complexity of the Halting Problem?",
            "question_type": "multiple_choice",
            "option_a": "Polynomial time (P)",
            "option_b": "Nondeterministic Polynomial (NP-Complete)",
            "option_c": "Undecidable",
            "option_d": "Linear time O(n)",
            "correct_answer": "C",
            "marks": "2",
            "explanation": "Alan Turing proved in 1936 that no general algorithm exists to decide the halting problem.",
            "order": "1",
        }
        response = self.client.post(
            reverse("instructor_question_create", args=[self.quiz.quiz_id]),
            post_data
        )
        self.assertRedirects(response, reverse("instructor_quiz_questions", args=[self.quiz.quiz_id]))

        question = Question.objects.filter(quiz=self.quiz).first()
        self.assertIsNotNone(question)
        self.assertEqual(question.question_text, "What is the computational complexity of the Halting Problem?")
        self.assertEqual(question.question_type, "multiple_choice")
        self.assertEqual(question.option_a, "Polynomial time (P)")
        self.assertEqual(question.option_b, "Nondeterministic Polynomial (NP-Complete)")
        self.assertEqual(question.option_c, "Undecidable")
        self.assertEqual(question.option_d, "Linear time O(n)")
        self.assertEqual(question.correct_answer, "C")
        self.assertEqual(question.marks, 2)
        self.assertEqual(question.order, 1)

    def test_instructor_can_add_true_false_question(self):
        self.client.login(username="prof_alan", password="securepassword123")
        post_data = {
            "question_text": "Every regular language is context-free.",
            "question_type": "true_false",
            "option_a": "True",
            "option_b": "False",
            "correct_answer": "True",
            "marks": "1",
            "explanation": "Regular languages are a strict subset of context-free languages in the Chomsky hierarchy.",
            "order": "2",
        }
        response = self.client.post(
            reverse("instructor_question_create", args=[self.quiz.quiz_id]),
            post_data
        )
        self.assertRedirects(response, reverse("instructor_quiz_questions", args=[self.quiz.quiz_id]))

        question = Question.objects.filter(quiz=self.quiz, order=2).first()
        self.assertIsNotNone(question)
        self.assertEqual(question.correct_answer, "True")

    def test_instructor_question_edit(self):
        question = Question.objects.create(
            quiz=self.quiz,
            question_text="Sample draft question",
            question_type="multiple_choice",
            option_a="Choice 1",
            option_b="Choice 2",
            correct_answer="A",
            marks=1,
            order=1
        )
        self.client.login(username="prof_alan", password="securepassword123")
        post_data = {
            "question_text": "Updated question text with refined clarity?",
            "question_type": "multiple_choice",
            "option_a": "First Choice",
            "option_b": "Second Choice",
            "option_c": "Third Choice",
            "option_d": "Fourth Choice",
            "correct_answer": "B",
            "marks": "3",
            "explanation": "Updated explanation for choice B.",
            "order": "1"
        }
        response = self.client.post(
            reverse("instructor_question_edit", args=[question.question_id]),
            post_data
        )
        self.assertRedirects(response, reverse("instructor_quiz_questions", args=[self.quiz.quiz_id]))

        question.refresh_from_db()
        self.assertEqual(question.question_text, "Updated question text with refined clarity?")
        self.assertEqual(question.correct_answer, "B")
        self.assertEqual(question.marks, 3)

    def test_instructor_question_delete(self):
        question = Question.objects.create(
            quiz=self.quiz,
            question_text="Question to be deleted",
            question_type="multiple_choice",
            option_a="A",
            option_b="B",
            correct_answer="A",
            marks=1,
            order=1
        )
        self.assertEqual(self.quiz.questions.count(), 1)

        self.client.login(username="prof_alan", password="securepassword123")
        response = self.client.post(reverse("instructor_question_delete", args=[question.question_id]))
        self.assertRedirects(response, reverse("instructor_quiz_questions", args=[self.quiz.quiz_id]))
        self.assertEqual(self.quiz.questions.count(), 0)

    def test_unauthorized_instructor_cannot_manage_another_instructors_quiz(self):
        # Secondary instructor logs in and tries to add question to primary instructor's quiz
        self.client.login(username="prof_ada", password="securepassword123")
        response = self.client.get(reverse("instructor_quiz_questions", args=[self.quiz.quiz_id]))
        self.assertEqual(response.status_code, 302)
        self.assertRedirects(response, reverse("instructor_courses"))

    def test_student_cannot_access_instructor_quiz_management(self):
        self.client.login(username="student_user", password="securepassword123")
        response = self.client.get(reverse("instructor_quiz_questions", args=[self.quiz.quiz_id]))
        self.assertEqual(response.status_code, 302)
        self.assertRedirects(response, reverse("dashboard"))

    def test_instructor_quiz_edit_updates_existing_record_and_preserves_course(self):
        initial_quiz_count = Quiz.objects.count()
        original_course_id = self.quiz.course.course_id
        quiz_id = self.quiz.quiz_id

        self.client.login(username="prof_alan", password="securepassword123")
        post_data = {
            "title": "Advanced Turing Machines & Complexity",
            "description": "Updated deep-dive syllabus description.",
            "pass_percentage": "80",
            "time_limit_minutes": "35",
            "max_attempts": "5",
            "is_active": "on",
        }
        response = self.client.post(
            reverse("instructor_quiz_edit", args=[quiz_id]),
            post_data
        )
        self.assertRedirects(response, reverse("instructor_quiz_edit", args=[quiz_id]))

        # Verify no duplicate quiz record was created
        self.assertEqual(Quiz.objects.count(), initial_quiz_count)

        # Verify existing quiz was updated
        self.quiz.refresh_from_db()
        self.assertEqual(self.quiz.quiz_id, quiz_id)
        self.assertEqual(self.quiz.course_id, original_course_id)
        self.assertEqual(self.quiz.title, "Advanced Turing Machines & Complexity")
        self.assertEqual(self.quiz.description, "Updated deep-dive syllabus description.")
        self.assertEqual(self.quiz.pass_percentage, 80)
        self.assertEqual(self.quiz.time_limit_minutes, 35)
        self.assertEqual(self.quiz.max_attempts, 5)
        self.assertTrue(self.quiz.is_active)

    def test_instructor_quiz_edit_validation_errors(self):
        self.client.login(username="prof_alan", password="securepassword123")
        post_data = {
            "title": "",
            "pass_percentage": "-10",
        }
        response = self.client.post(
            reverse("instructor_quiz_edit", args=[self.quiz.quiz_id]),
            post_data
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Quiz title is required.")

        # Ensure database record was NOT corrupted or changed
        self.quiz.refresh_from_db()
        self.assertNotEqual(self.quiz.title, "")
        self.assertIsNotNone(self.quiz.course_id)

    def test_instructor_quiz_edit_unauthorized(self):
        self.client.login(username="prof_ada", password="securepassword123")
        response = self.client.post(
            reverse("instructor_quiz_edit", args=[self.quiz.quiz_id]),
            {"title": "Hacked Title"}
        )
        self.assertEqual(response.status_code, 302)
        self.assertRedirects(response, reverse("instructor_courses"))

        self.quiz.refresh_from_db()
        self.assertNotEqual(self.quiz.title, "Hacked Title")


class FeedbackModelAndSubmissionViewTests(TestCase):
    def setUp(self):
        self.instructor = Instructor.objects.create(
            first_name="Guido",
            last_name="Rossum",
            email="guido@edulearn.test",
            specialization="Python & Systems"
        )
        self.course = Course.objects.create(
            title="Modern Python Masterclass",
            category="programming",
            price=Decimal("49.99"),
            description="Deep dive into Python architecture.",
            duration="8 Weeks",
            instructor=self.instructor,
            is_active=True
        )
        self.user = User.objects.create_user(
            username="student_alice",
            email="alice@edulearn.test",
            password="alicepassword123"
        )
        UserProfile.objects.create(user=self.user, role="student")
        self.student = Student.objects.create(
            first_name="Alice",
            last_name="Smith",
            email="alice@edulearn.test"
        )

    def test_feedback_model_creation_and_course_properties(self):
        feedback = Feedback.objects.create(
            student=self.student,
            course=self.course,
            rating=5,
            comment="Incredible course! Highly recommended."
        )
        self.assertEqual(feedback.rating, 5)
        self.assertEqual(feedback.comment, "Incredible course! Highly recommended.")
        self.assertEqual(self.course.feedback_count, 1)
        self.assertEqual(self.course.average_rating, 5.0)

    def test_submit_feedback_not_enrolled(self):
        self.client.login(username="student_alice", password="alicepassword123")
        response = self.client.post(
            reverse("submit_feedback", args=[self.course.course_id]),
            {"rating": "4", "comment": "Good course"}
        )
        self.assertRedirects(response, reverse("dashboard"))
        self.assertEqual(Feedback.objects.count(), 0)


    def test_submit_and_update_feedback_enrolled(self):
        Enrollment.objects.create(
            student=self.student,
            course=self.course,
            status="active"
        )
        self.client.login(username="student_alice", password="alicepassword123")
        
        # 1. First submission
        response = self.client.post(
            reverse("submit_feedback", args=[self.course.course_id]),
            {"rating": "5", "comment": "Outstanding depth!"}
        )
        self.assertRedirects(response, reverse("dashboard"))
        self.assertEqual(Feedback.objects.count(), 1)
        fb = Feedback.objects.get(student=self.student, course=self.course)
        self.assertEqual(fb.rating, 5)
        self.assertEqual(fb.comment, "Outstanding depth!")

        # 2. Update existing submission
        response2 = self.client.post(
            reverse("submit_feedback", args=[self.course.course_id]),
            {"rating": "4", "comment": "Updated thoughts after completing all modules."}
        )
        self.assertRedirects(response2, reverse("dashboard"))
        self.assertEqual(Feedback.objects.count(), 1)  # Still 1 record (unique_together updated)
        fb.refresh_from_db()
        self.assertEqual(fb.rating, 4)
        self.assertEqual(fb.comment, "Updated thoughts after completing all modules.")

    def test_submit_feedback_invalid_rating(self):
        Enrollment.objects.create(
            student=self.student,
            course=self.course,
            status="active"
        )
        self.client.login(username="student_alice", password="alicepassword123")
        response = self.client.post(
            reverse("submit_feedback", args=[self.course.course_id]),
            {"rating": "10", "comment": "Too high rating"}
        )
        self.assertRedirects(response, reverse("dashboard"))
        self.assertEqual(Feedback.objects.count(), 0)

    def test_student_my_courses_card_states_and_actions(self):
        # 1. Not Started course (active enrollment, active quiz with 0 attempts)
        Quiz.objects.create(
            course=self.course,
            title="Python Basics Quiz",
            is_active=True
        )
        Enrollment.objects.create(
            student=self.student,
            course=self.course,
            status="active"
        )

        # 2. Active in-progress course (active enrollment with quiz attempt)
        course_active = Course.objects.create(
            title="Django Web Craft",
            category="web_development",
            price=Decimal("59.99"),
            description="Build scalable web apps with Django.",
            duration="10 Weeks",
            instructor=self.instructor,
            is_active=True
        )
        quiz_a1 = Quiz.objects.create(course=course_active, title="Models Quiz", is_active=True)
        Quiz.objects.create(course=course_active, title="Views Quiz", is_active=True)
        QuizAttempt.objects.create(
            quiz=quiz_a1,
            student=self.student,
            score=Decimal("8.00"),
            total_marks=Decimal("10.00"),
            percentage=Decimal("80.00"),
            passed=True
        )
        Enrollment.objects.create(
            student=self.student,
            course=course_active,
            status="active"
        )

        # 3. Completed course (status="completed" -> 100%, View Certificate)
        course_completed = Course.objects.create(
            title="SQL Data Modeling",
            category="data_science",
            price=Decimal("39.99"),
            description="Master relational schema design.",
            duration="6 Weeks",
            instructor=self.instructor,
            is_active=True
        )
        Enrollment.objects.create(
            student=self.student,
            course=course_completed,
            status="completed"
        )

        self.client.login(username="student_alice", password="alicepassword123")
        response = self.client.get(reverse("dashboard") + "?tab=courses")
        self.assertEqual(response.status_code, 200)

        html = response.content.decode("utf-8")
        self.assertIn("student-my-courses-grid", html)
        self.assertIn("studentFeedbackModal", html)
        self.assertIn("Not Started", html)
        self.assertIn("Start Learning", html)
        self.assertIn("0%", html)
        self.assertIn("Continue Learning", html)
        self.assertIn("Completed", html)
        self.assertIn("100%", html)
        self.assertIn("View Certificate", html)
        self.assertIn(reverse("course_completion", args=[course_completed.course_id]), html)
        self.assertIn("Give Feedback", html)
        self.assertNotIn("Your Rating:", html)
        self.assertNotIn("/ 5.0", html)

    def test_student_my_courses_feedback_modal_submission_update_and_rating_format(self):
        Enrollment.objects.create(
            student=self.student,
            course=self.course,
            status="active"
        )
        self.client.login(username="student_alice", password="alicepassword123")

        courses_url = reverse("dashboard") + "?tab=courses"
        res_before = self.client.get(courses_url)
        self.assertContains(res_before, "Give Feedback")
        self.assertNotContains(res_before, "Your Rating:")

        res_post = self.client.post(
            reverse("submit_feedback", args=[self.course.course_id]),
            {
                "rating": "4",
                "comment": "Very practical lessons.",
                "next": courses_url,
            },
            follow=True
        )
        self.assertRedirects(res_post, courses_url)
        html_after = res_post.content.decode("utf-8")
        self.assertInHTML('<span class="student-feedback-label">Your Rating:</span>', html_after)
        self.assertInHTML('<span class="student-feedback-rating">4.0</span>', html_after)
        self.assertIn("Very practical lessons.", html_after)
        self.assertIn("Update Feedback", html_after)
        self.assertIn('data-mode="update"', html_after)
        self.assertIn('data-rating="4"', html_after)
        self.assertNotIn("4.0 / 5.0", html_after)
        self.assertNotIn("/ 5.0", html_after)

        # Updating existing feedback keeps single record and updates rating text
        res_update = self.client.post(
            reverse("submit_feedback", args=[self.course.course_id]),
            {
                "rating": "5",
                "comment": "Updated: best Python course.",
                "next": courses_url,
            },
            follow=True
        )
        self.assertEqual(res_update.status_code, 200)
        self.assertEqual(Feedback.objects.count(), 1)
        html_updated = res_update.content.decode("utf-8")
        self.assertInHTML('<span class="student-feedback-label">Your Rating:</span>', html_updated)
        self.assertInHTML('<span class="student-feedback-rating">5.0</span>', html_updated)
        self.assertIn("Updated: best Python course.", html_updated)
        self.assertIn('data-rating="5"', html_updated)
        self.assertNotIn("5.0 / 5.0", html_updated)


class CourseCompletionViewTests(TestCase):
    def setUp(self):
        self.client = Client()

        # Instructor
        self.instructor_user = User.objects.create_user(
            username="prof_smith",
            email="smith@example.com",
            password="smithpassword123",
            first_name="John",
            last_name="Smith"
        )
        self.instructor = Instructor.objects.create(
            first_name="John",
            last_name="Smith",
            email="smith@example.com",
            phone="9876543210",
            specialization="Data Science"
        )
        UserProfile.objects.create(user=self.instructor_user, role="instructor")

        # Student
        self.student_user = User.objects.create_user(
            username="harsh_student",
            email="harsh@example.com",
            password="harshpassword123",
            first_name="Harsh",
            last_name="Mordiya"
        )
        self.student = Student.objects.create(
            first_name="Harsh",
            last_name="Mordiya",
            email="harsh@example.com",
            phone="8511530779",
            date_of_birth="2000-01-01",
            address="Navsari"
        )
        UserProfile.objects.create(user=self.student_user, role="student")

        # Admin user
        self.admin_user = User.objects.create_superuser(
            username="site_admin",
            email="admin@example.com",
            password="adminpassword123"
        )
        UserProfile.objects.create(user=self.admin_user, role="admin")

        # Unenrolled student
        self.other_user = User.objects.create_user(
            username="other_student",
            email="other@example.com",
            password="otherpassword123"
        )
        self.other_student = Student.objects.create(
            first_name="Other",
            last_name="User",
            email="other@example.com",
            phone="1112223334"
        )
        UserProfile.objects.create(user=self.other_user, role="student")

        # Course
        self.course = Course.objects.create(
            title="Data Science & Analytics",
            category="data_science",
            price=Decimal("15000.00"),
            description="Complete data science from scratch",
            duration="10 hours",
            instructor=self.instructor,
            is_active=True
        )

    def test_course_model_attributes_and_str(self):
        """Verify Course model fields and __str__."""
        self.assertEqual(str(self.course), "Data Science & Analytics")
        self.assertEqual(self.course.category, "data_science")
        self.assertEqual(self.course.instructor.full_name, "John Smith")
        self.assertTrue(self.course.is_active)

    def test_completed_student_can_view_certificate(self):
        """Student with status='completed' can view the certificate with all credentials."""
        enrollment = Enrollment.objects.create(
            student=self.student,
            course=self.course,
            status="completed"
        )
        self.client.login(username="harsh_student", password="harshpassword123")
        url = reverse("course_completion", args=[self.course.course_id])
        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "course_completion.html")
        self.assertEqual(response.context["course"], self.course)
        self.assertEqual(response.context["student"], self.student)
        self.assertEqual(response.context["enrollment"], enrollment)
        self.assertIn("EDU-", response.context["cert_id"])
        self.assertContains(response, "Certificate of Completion")
        self.assertContains(response, "Harsh Mordiya")
        self.assertContains(response, "Data Science &amp; Analytics")
        self.assertContains(response, "John Smith")

    def test_active_student_can_mark_complete(self):
        """Student with status='active' can mark course complete via POST."""
        enrollment = Enrollment.objects.create(
            student=self.student,
            course=self.course,
            status="active"
        )
        self.client.login(username="harsh_student", password="harshpassword123")
        url = reverse("course_completion", args=[self.course.course_id])

        # POST action=mark_complete
        response = self.client.post(url, {"action": "mark_complete"})
        self.assertRedirects(response, url)

        enrollment.refresh_from_db()
        self.assertEqual(enrollment.status, "completed")

    def test_unenrolled_student_redirected(self):
        """Unenrolled student cannot access certificate and gets redirected to course detail."""
        self.client.login(username="other_student", password="otherpassword123")
        url = reverse("course_completion", args=[self.course.course_id])
        response = self.client.get(url)

        self.assertRedirects(response, reverse("course_detail", args=[self.course.course_id]))

    def test_admin_can_preview_certificate(self):
        """Staff/admin can view/preview certificate even if not enrolled."""
        self.client.login(username="site_admin", password="adminpassword123")
        url = reverse("course_completion", args=[self.course.course_id])
        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Certificate of Completion")


    def test_completion_page_renders_feedback_form(self):
        """Completion page renders interactive feedback form."""
        Enrollment.objects.create(
            student=self.student,
            course=self.course,
            status="completed"
        )
        self.client.login(username="harsh_student", password="harshpassword123")
        url = reverse("course_completion", args=[self.course.course_id])
        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Rate Your Experience")
        self.assertContains(response, "star-btn")
        self.assertContains(response, "feedbackComment")
        self.assertContains(response, "Submit Course Feedback")

    def test_submit_feedback_via_submit_feedback_with_next_redirect(self):
        """Posting to submit_feedback with next parameter redirects back to course_completion."""
        Enrollment.objects.create(
            student=self.student,
            course=self.course,
            status="completed"
        )
        self.client.login(username="harsh_student", password="harshpassword123")
        completion_url = reverse("course_completion", args=[self.course.course_id])
        submit_url = reverse("submit_feedback", args=[self.course.course_id])

        response = self.client.post(submit_url, {
            "rating": "5",
            "comment": "Incredible course on data science, very comprehensive!",
            "next": completion_url + "#feedback-section"
        })

        self.assertRedirects(response, completion_url + "#feedback-section")
        self.assertEqual(Feedback.objects.filter(student=self.student, course=self.course).count(), 1)
        fb = Feedback.objects.get(student=self.student, course=self.course)
        self.assertEqual(fb.rating, 5)
        self.assertIn("Incredible course", fb.comment)

    def test_submit_and_update_feedback_direct_completion_view(self):
        """Posting directly to course_completion with action=submit_feedback saves and updates feedback."""
        Enrollment.objects.create(
            student=self.student,
            course=self.course,
            status="completed"
        )
        self.client.login(username="harsh_student", password="harshpassword123")
        url = reverse("course_completion", args=[self.course.course_id])

        # 1. Submit initial feedback
        response = self.client.post(url, {
            "action": "submit_feedback",
            "rating": "4",
            "comment": "Very practical and well organized."
        })
        self.assertRedirects(response, url)
        fb = Feedback.objects.get(student=self.student, course=self.course)
        self.assertEqual(fb.rating, 4)

        # 2. Update feedback to 5 stars
        response2 = self.client.post(url, {
            "action": "submit_feedback",
            "rating": "5",
            "comment": "Updated: Absolute 5-star experience after final capstone!"
        })
        self.assertRedirects(response2, url)
        fb.refresh_from_db()
        self.assertEqual(fb.rating, 5)
        self.assertIn("Absolute 5-star", fb.comment)

    def test_completion_page_displays_existing_feedback(self):
        """When student has previously given feedback, existing review showcase is displayed."""
        Enrollment.objects.create(
            student=self.student,
            course=self.course,
            status="completed"
        )
        Feedback.objects.create(
            student=self.student,
            course=self.course,
            rating=5,
            comment="The instructor Astha was crystal clear on algorithms."
        )
        self.client.login(username="harsh_student", password="harshpassword123")
        url = reverse("course_completion", args=[self.course.course_id])
        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Verified Review Submitted")
        self.assertContains(response, "Rating: 5.0")
        self.assertNotContains(response, "/ 5.0")
        self.assertContains(response, "The instructor Astha was crystal clear on algorithms.")
        self.assertContains(response, "Edit My Feedback")


    def test_anonymous_user_can_view_course_detail(self):
        """Anonymous (unauthenticated) visitor can view course detail without errors."""
        url = reverse("course_detail", args=[self.course.course_id])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Data Science")

    def test_admin_and_instructor_can_reply_to_feedback(self):
        """Admin and Instructor can reply to feedback and delete reply."""
        fb = Feedback.objects.create(
            student=self.student,
            course=self.course,
            rating=5,
            comment="Awesome teaching!"
        )
        reply_url = reverse("feedback_reply", args=[fb.feedback_id])

        # 1. Instructor reply
        self.client.login(username="prof_smith", password="smithpassword123")
        res = self.client.post(reply_url, {
            "reply_text": "Thank you for the kind words!",
            "action": "save"
        })
        self.assertEqual(res.status_code, 302)
        fb.refresh_from_db()
        self.assertEqual(fb.reply_text, "Thank you for the kind words!")
        self.assertTrue(fb.is_replied)

        # 2. View on course detail displays reply
        detail_res = self.client.get(reverse("course_detail", args=[self.course.course_id]))
        self.assertContains(detail_res, "Thank you for the kind words!")
        self.assertContains(detail_res, "Response from Course Faculty / Instructor")

        # 3. Admin can update reply
        self.client.login(username="site_admin", password="adminpassword123")
        res_admin = self.client.post(reply_url, {
            "reply_text": "Admin approved: Congratulations Harsh!",
            "action": "save"
        })
        self.assertEqual(res_admin.status_code, 302)
        fb.refresh_from_db()
        self.assertEqual(fb.reply_text, "Admin approved: Congratulations Harsh!")

        # 4. Admin can delete reply
        res_del = self.client.post(reply_url, {"action": "delete"})
        self.assertEqual(res_del.status_code, 302)
        fb.refresh_from_db()
        self.assertEqual(fb.reply_text, "")
        self.assertFalse(fb.is_replied)

    def test_unauthorized_student_cannot_reply_to_feedback(self):
        """Regular student cannot reply to feedback."""
        fb = Feedback.objects.create(
            student=self.student,
            course=self.course,
            rating=5,
            comment="Great class."
        )
        reply_url = reverse("feedback_reply", args=[fb.feedback_id])
        self.client.login(username="other_student", password="otherpassword123")
        res = self.client.post(reply_url, {
            "reply_text": "I am not allowed to reply",
            "action": "save"
        })
        fb.refresh_from_db()
        self.assertEqual(fb.reply_text, "")


    def test_duplicate_feedback_prevented_at_model_level(self):
        """Model clean() and database constraint prevent duplicate feedback for same student and course."""
        from django.db import IntegrityError
        from django.core.exceptions import ValidationError

        # First feedback
        Feedback.objects.create(
            student=self.student,
            course=self.course,
            rating=5,
            comment="First review"
        )

        # Attempting clean() on a new feedback for the same student and course raises ValidationError
        dup_feedback = Feedback(
            student=self.student,
            course=self.course,
            rating=4,
            comment="Duplicate review"
        )
        with self.assertRaises(ValidationError):
            dup_feedback.clean()

        # Attempting direct database insert raises IntegrityError
        with self.assertRaises(IntegrityError):
            Feedback.objects.create(
                student=self.student,
                course=self.course,
                rating=4,
                comment="Duplicate review"
            )

    def test_feedback_form_duplicate_validation(self):
        """FeedbackForm raises validation error when duplicate feedback is submitted."""
        Feedback.objects.create(
            student=self.student,
            course=self.course,
            rating=5,
            comment="First review"
        )
        from core.forms import FeedbackForm
        form = FeedbackForm(
            data={"rating": "4", "comment": "Another review"},
            student=self.student,
            course=self.course
        )
        self.assertFalse(form.is_valid())
        self.assertIn("already submitted feedback", str(form.errors))

    def test_submit_feedback_view_prevents_duplicate_and_updates(self):
        """submit_feedback updates the existing record, strictly maintaining 1 feedback per student per course."""
        Enrollment.objects.create(student=self.student, course=self.course, status="completed")
        self.client.login(username="harsh_student", password="harshpassword123")
        url = reverse("submit_feedback", args=[self.course.course_id])

        # 1. First submission
        res1 = self.client.post(url, {"rating": "4", "comment": "Initial review"})
        self.assertEqual(res1.status_code, 302)
        self.assertEqual(Feedback.objects.filter(student=self.student, course=self.course).count(), 1)
        fb = Feedback.objects.get(student=self.student, course=self.course)
        self.assertEqual(fb.rating, 4)

        # 2. Second submission for same course
        res2 = self.client.post(url, {"rating": "5", "comment": "Updated review"})
        self.assertEqual(res2.status_code, 302)
        # Count MUST remain exactly 1 (no duplicates)
        self.assertEqual(Feedback.objects.filter(student=self.student, course=self.course).count(), 1)
        fb.refresh_from_db()
        self.assertEqual(fb.rating, 5)
        self.assertEqual(fb.comment, "Updated review")

    def test_numeric_rating_controls_and_displays_and_back_to_home_links(self):
        """Completion rating selector displays clean 1-5 numbers, 1.0 rating renders across pages, and info pages show Back to Home."""
        Enrollment.objects.create(student=self.student, course=self.course, status="completed")
        Feedback.objects.create(student=self.student, course=self.course, rating=1, comment="Needs more examples.")

        self.client.login(username="harsh_student", password="harshpassword123")
        comp_res = self.client.get(reverse("course_completion", args=[self.course.course_id]))
        self.assertEqual(comp_res.status_code, 200)
        for val in range(1, 6):
            self.assertContains(comp_res, f'data-value="{val}"')
            self.assertContains(comp_res, f">{val}</button>")
        self.assertContains(comp_res, "Rating: 1.0")
        self.assertNotContains(comp_res, "1.0 / 5.0")
        self.assertNotContains(comp_res, "Star - Poor")

        detail_res = self.client.get(reverse("course_detail", args=[self.course.course_id]))
        self.assertContains(detail_res, "Rating: 1.0")
        self.assertNotContains(detail_res, "1.0 / 5.0")
        self.assertContains(detail_res, "out of 5.0")

        profile_res = self.client.get(reverse("student_profile"))
        self.assertContains(profile_res, "Rating: 1.0")
        self.assertNotContains(profile_res, "1.0 / 5.0")

        self.client.login(username="site_admin", password="adminpassword123")
        admin_fb_res = self.client.get(reverse("admin_feedbacks"))
        self.assertContains(admin_fb_res, "Rating: 1.0")
        self.assertNotContains(admin_fb_res, "1.0 / 5.0")

        for route_name in ("help_center", "privacy_policy", "terms_of_service"):
            info_res = self.client.get(reverse(route_name))
            self.assertEqual(info_res.status_code, 200)
            self.assertContains(info_res, "Back to Home")


class HomeViewTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.instructor = Instructor.objects.create(
            first_name="Asha",
            last_name="Patel",
            email="asha.home@edulearn.test",
            specialization="Data Science",
        )
        self.s1 = Student.objects.create(first_name="S1", last_name="One", email="s1@edulearn.test")
        self.s2 = Student.objects.create(first_name="S2", last_name="Two", email="s2@edulearn.test")

        self.c_newest_low = Course.objects.create(
            title="Newest Unenrolled Course",
            category="programming",
            price=Decimal("499.00"),
            description="Brand new course with zero enrollments.",
            duration="4 hours",
            instructor=self.instructor,
            is_active=True,
        )
        self.c_rated_one = Course.objects.create(
            title="Top Rated Course",
            category="web_development",
            price=Decimal("999.00"),
            description="Popular course with high rating.",
            duration="6 hours",
            instructor=self.instructor,
            is_active=True,
        )
        self.c_most_enrolled = Course.objects.create(
            title="Most Enrolled Course",
            category="data_science",
            price=Decimal("1499.00"),
            description="Course with highest student enrollment.",
            duration="10 hours",
            instructor=self.instructor,
            is_active=True,
        )
        self.c_draft = Course.objects.create(
            title="Hidden Draft Course",
            category="design",
            price=Decimal("799.00"),
            description="Should not appear on homepage.",
            duration="3 hours",
            instructor=self.instructor,
            is_active=False,
        )

        # 2 active/completed enrollments on c_most_enrolled, 1 cancelled (excluded)
        Enrollment.objects.create(student=self.s1, course=self.c_most_enrolled, status="active")
        Enrollment.objects.create(student=self.s2, course=self.c_most_enrolled, status="completed")

        # 1 enrollment + 5.0 rating on c_rated_one
        Enrollment.objects.create(student=self.s1, course=self.c_rated_one, status="active")
        Feedback.objects.create(student=self.s1, course=self.c_rated_one, rating=5, comment="Great!")

        # Cancelled enrollment should not count toward top_enrolled_count
        Enrollment.objects.create(student=self.s2, course=self.c_newest_low, status="cancelled")

    def test_homepage_renders_bootstrap_layout_and_top_courses_order(self):
        response = self.client.get(reverse("home"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "bootstrap@5.3.3/dist/css/bootstrap.min.css")
        self.assertContains(response, "Most Popular Courses")
        self.assertNotContains(response, "Hidden Draft Course")

        courses = list(response.context["courses"])
        titles = [c.title for c in courses]
        self.assertEqual(
            titles,
            ["Most Enrolled Course", "Top Rated Course", "Newest Unenrolled Course"],
        )
        self.assertEqual(courses[0].top_enrolled_count, 2)
        self.assertEqual(courses[1].top_enrolled_count, 1)
        self.assertEqual(courses[1].top_avg_rating, 5.0)
        self.assertEqual(courses[2].top_enrolled_count, 0)

    def test_guest_sees_view_details_and_login_to_enroll_without_add_to_cart(self):
        home_res = self.client.get(reverse("home"))
        list_res = self.client.get(reverse("course_list"))
        detail_res = self.client.get(reverse("course_detail", args=[self.c_most_enrolled.course_id]))

        for res in (home_res, list_res):
            self.assertContains(res, "View Details")
            self.assertNotContains(res, "Add to Cart")

        self.assertContains(detail_res, "Login to Enroll")
        self.assertNotContains(detail_res, "Add to Cart & Enroll")

    def test_enrolled_student_hides_add_to_cart_and_shows_enrolled_badge(self):
        s2_user = User.objects.create_user(username="s2_user", email="s2@edulearn.test", password="pw123456")
        UserProfile.objects.create(user=s2_user, role="student")
        self.client.login(username="s2_user", password="pw123456")

        # s2 has completed c_most_enrolled, not enrolled in c_rated_one, and cancelled in c_newest_low
        for route_name in ("home", "course_list"):
            res = self.client.get(reverse(route_name))
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.context["enrolled_course_ids"], {self.c_most_enrolled.course_id})
            self.assertContains(res, "View Details")
            self.assertContains(res, "Enrolled")
            # Unenrolled courses still offer Add to Cart
            self.assertContains(res, reverse("add_to_cart", args=[self.c_rated_one.course_id]))
            # Enrolled course must NOT offer Add to Cart
            self.assertNotContains(res, reverse("add_to_cart", args=[self.c_most_enrolled.course_id]))

        detail_enrolled = self.client.get(reverse("course_detail", args=[self.c_most_enrolled.course_id]))
        self.assertContains(detail_enrolled, "Already Enrolled (Completed)")
        self.assertContains(detail_enrolled, "Go to My Dashboard")
        self.assertNotContains(detail_enrolled, "Add to Cart & Enroll")

        detail_unenrolled = self.client.get(reverse("course_detail", args=[self.c_rated_one.course_id]))
        self.assertContains(detail_unenrolled, "Add to Cart & Enroll")
        self.assertNotContains(detail_unenrolled, "Already Enrolled")

    def test_instructor_does_not_see_add_to_cart(self):
        inst_user = User.objects.create_user(username="asha_inst", email="asha.home@edulearn.test", password="pw123456")
        UserProfile.objects.create(user=inst_user, role="instructor")
        self.client.login(username="asha_inst", password="pw123456")

        for route_name in ("home", "course_list"):
            res = self.client.get(reverse(route_name))
            self.assertContains(res, "View Details")
            self.assertNotContains(res, "Add to Cart")

        detail_res = self.client.get(reverse("course_detail", args=[self.c_most_enrolled.course_id]))
        self.assertNotContains(detail_res, "Add to Cart & Enroll")

    def test_homepage_and_dedicated_about_us_page(self):
        home_res = self.client.get(reverse("home"))
        self.assertEqual(home_res.status_code, 200)
        self.assertContains(home_res, 'id="about-us"')
        self.assertContains(home_res, "About Us")
        self.assertContains(home_res, reverse("about"))

        about_res = self.client.get(reverse("about"))
        self.assertEqual(about_res.status_code, 200)
        self.assertContains(about_res, "bootstrap@5.3.3/dist/css/bootstrap.min.css")
        self.assertContains(about_res, "About EduLearn")
        self.assertContains(about_res, "Making Practical Education Straightforward")
        self.assertEqual(about_res.context["total_courses"], 3)
        self.assertEqual(about_res.context["total_instructors"], 1)
        self.assertEqual(about_res.context["total_enrolled_students"], 2)
        self.assertEqual(about_res.context["total_categories"], len(Course.CATEGORY_CHOICES))

    def test_structural_css_mobile_nav_static_logo_and_login_next(self):
        home_res = self.client.get(reverse("home"))
        self.assertContains(home_res, 'id="mobileNavToggle"')
        self.assertContains(home_res, 'id="mainNavMenu"')
        self.assertContains(home_res, "core/images/edulogo.png")
        self.assertNotContains(home_res, "core/imges/")

        detail_url = reverse("course_detail", args=[self.c_most_enrolled.course_id])
        detail_res = self.client.get(detail_url)
        self.assertContains(detail_res, f'{reverse("login")}?next={detail_url}')

    def test_homepage_testimonials_and_benefits_sections(self):
        # Draft course feedback and blank comment should be excluded
        Feedback.objects.create(student=self.s1, course=self.c_draft, rating=5, comment="Draft course comment")
        Feedback.objects.create(student=self.s2, course=self.c_most_enrolled, rating=4, comment="")

        res = self.client.get(reverse("home"))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, "Designed for Your Success")
        self.assertContains(res, 'id="testimonials"')
        self.assertContains(res, "What Our Students Say")
        self.assertContains(res, "Rating: 5.0")
        self.assertNotContains(res, "/ 5.0")
        self.assertContains(res, "Great!")
        self.assertContains(res, "S1 One")
        self.assertContains(res, "Top Rated Course")
        self.assertNotContains(res, "Draft course comment")

        # Empty state fallback when no active course reviews with comments exist
        Feedback.objects.all().delete()
        empty_res = self.client.get(reverse("home"))
        self.assertContains(empty_res, "Verified Learner Reviews Coming Soon")


class NotificationTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.u1 = User.objects.create_user(username="notif_student", email="notif1@edulearn.test", password="pw123456")
        self.u2 = User.objects.create_user(username="other_notif_student", email="notif2@edulearn.test", password="pw123456")
        self.admin_user = User.objects.create_superuser(username="notif_admin", email="nadmin@edulearn.test", password="pw123456")
        UserProfile.objects.create(user=self.u1, role="student")
        UserProfile.objects.create(user=self.u2, role="student")

        self.student = Student.objects.create(first_name="Notif", last_name="Student", email="notif1@edulearn.test")
        self.course = Course.objects.create(
            title="Notification Course",
            category="programming",
            price=Decimal("499.00"),
            description="Course for notification testing.",
            duration="4 weeks",
            is_active=True,
        )

    def test_notification_model_fields_and_ordering(self):
        n1 = Notification.objects.create(user=self.u1, title="First", message="First body")
        n2 = Notification.objects.create(user=self.u1, title="Second", message="Second body")
        self.assertIsNotNone(n1.timestamp)
        self.assertFalse(n1.is_read)
        self.assertIn("First", str(n1))
        self.assertEqual(list(Notification.objects.all()), [n2, n1])

    def test_notifications_list_isolation_mark_read_and_admin_broadcast(self):
        # Unauthenticated redirects to login
        guest_res = self.client.get(reverse("notifications_list"))
        self.assertEqual(guest_res.status_code, 302)

        n_u1 = Notification.objects.create(user=self.u1, title="Private U1", message="Only for U1")
        n_u2 = Notification.objects.create(user=self.u2, title="Private U2", message="Only for U2")
        n_all = Notification.objects.create(user=None, title="System Maintenance", message="Scheduled update")

        self.client.login(username="notif_student", password="pw123456")
        res = self.client.get(reverse("notifications_list"))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, "Private U1")
        self.assertContains(res, "System Maintenance")
        self.assertNotContains(res, "Private U2")
        self.assertEqual(res.context["unread_count"], 2)
        self.assertEqual(res.context["nav_unread_notifications_count"], 2)

        # Mark single notification read
        mark_res = self.client.post(reverse("notification_mark_read", args=[n_u1.notification_id]))
        self.assertRedirects(mark_res, reverse("notifications_list"))
        n_u1.refresh_from_db()
        self.assertTrue(n_u1.is_read)

        # Mark all remaining notifications read
        all_res = self.client.post(reverse("notifications_mark_all_read"))
        self.assertRedirects(all_res, reverse("notifications_list"))
        n_all.refresh_from_db()
        self.assertTrue(n_all.is_read)

        # Admin can create broadcast notification via POST
        self.client.login(username="notif_admin", password="pw123456")
        post_res = self.client.post(
            reverse("notifications_list"),
            {"title": "New Term", "message": "Spring courses are live!", "target_user": ""},
        )
        self.assertRedirects(post_res, reverse("notifications_list"))
        self.assertTrue(Notification.objects.filter(title="New Term", user__isnull=True).exists())

    def test_course_completion_and_feedback_reply_create_notifications(self):
        Enrollment.objects.create(student=self.student, course=self.course, status="active")
        self.client.login(username="notif_student", password="pw123456")

        comp_url = reverse("course_completion", args=[self.course.course_id])
        self.client.post(comp_url, {"action": "mark_complete"})
        self.assertTrue(
            Notification.objects.filter(user=self.u1, title__icontains="Course Completed").exists()
        )

        fb = Feedback.objects.create(student=self.student, course=self.course, rating=5, comment="Nice!")
        self.client.login(username="notif_admin", password="pw123456")
        self.client.post(
            reverse("feedback_reply", args=[fb.feedback_id]),
            {"reply_text": "Glad you liked it!", "action": "save"},
        )
        self.assertTrue(
            Notification.objects.filter(user=self.u1, title__icontains="New Reply").exists()
        )

    def test_admin_notifications_composer_audience_validation_and_delete(self):
        # Non-admin student cannot access admin notifications composer
        self.client.login(username="notif_student", password="pw123456")
        denied = self.client.get(reverse("admin_notifications"))
        self.assertEqual(denied.status_code, 302)
        self.assertRedirects(denied, reverse("dashboard"))

        # Admin can view composer with live preview UI
        self.client.login(username="notif_admin", password="pw123456")
        get_res = self.client.get(reverse("admin_notifications"))
        self.assertEqual(get_res.status_code, 200)
        self.assertContains(get_res, "Admin Notifications Center")
        self.assertContains(get_res, "Live Recipient Preview")
        self.assertContains(get_res, 'id="adminNotificationForm"')

        # Validation: specific audience requires target_user; invalid link rejected
        bad_res = self.client.post(
            reverse("admin_notifications"),
            {
                "audience": "specific",
                "target_user": "",
                "title": "Hello",
                "message": "Body text",
                "link": "javascript:alert(1)",
            },
        )
        self.assertEqual(bad_res.status_code, 200)
        self.assertContains(bad_res, "Please select a recipient user")
        self.assertContains(bad_res, "Destination link must start with")

        # Broadcast notification with destination link
        broadcast_res = self.client.post(
            reverse("admin_notifications"),
            {
                "audience": "all",
                "title": "Spring Catalog Launch",
                "message": "Check out our latest courses.",
                "link": "/courses/",
            },
            follow=True,
        )
        self.assertEqual(broadcast_res.status_code, 200)
        self.assertTrue(
            Notification.objects.filter(user__isnull=True, title="Spring Catalog Launch", link="/courses/").exists()
        )

        # Student-group notification targets all active students (u1 & u2)
        students_res = self.client.post(
            reverse("admin_notifications"),
            {
                "audience": "students",
                "title": "Quiz Week",
                "message": "Complete your weekly assessments.",
                "link": "/dashboard/",
            },
            follow=True,
        )
        self.assertEqual(students_res.status_code, 200)
        self.assertEqual(Notification.objects.filter(title="Quiz Week").count(), 2)

        # Specific user notification & admin delete
        spec_res = self.client.post(
            reverse("admin_notifications"),
            {
                "audience": "specific",
                "target_user": self.u1.id,
                "title": "Personal Note",
                "message": "Just for you.",
                "link": "",
            },
            follow=True,
        )
        self.assertEqual(spec_res.status_code, 200)
        created_notif = Notification.objects.get(user=self.u1, title="Personal Note")

        del_res = self.client.post(
            reverse("admin_notification_delete", args=[created_notif.notification_id]),
            follow=True,
        )
        self.assertEqual(del_res.status_code, 200)
        self.assertFalse(Notification.objects.filter(notification_id=created_notif.notification_id).exists())

    def test_student_and_instructor_dashboards_list_notifications(self):
        student_notif = Notification.objects.create(
            user=self.u1,
            title="Student Dashboard Alert",
            message="Your enrollment is active.",
            link="/courses/",
        )
        broadcast_notif = Notification.objects.create(
            user=None,
            title="Platform Maintenance Notice",
            message="Scheduled upgrade on Sunday.",
        )
        Notification.objects.create(
            user=self.u2,
            title="Other User Secret",
            message="Should not appear for student 1.",
        )

        # Student Dashboard renders notifications list directly
        self.client.login(username="notif_student", password="pw123456")
        stu_res = self.client.get(reverse("dashboard"))
        self.assertEqual(stu_res.status_code, 200)
        self.assertContains(stu_res, "dashboard-notifications-panel")
        self.assertContains(stu_res, "Student Dashboard Alert")
        self.assertContains(stu_res, "Platform Maintenance Notice")
        self.assertContains(stu_res, "2 Unread")
        self.assertContains(stu_res, reverse("notifications_list"))
        self.assertNotContains(stu_res, "Other User Secret")

        # Mark single notification read from Student Dashboard redirects back cleanly
        mark_res = self.client.post(
            reverse("notification_mark_read", args=[student_notif.notification_id]),
            {"next": reverse("dashboard")},
            follow=True,
        )
        self.assertRedirects(mark_res, reverse("dashboard"))
        student_notif.refresh_from_db()
        self.assertTrue(student_notif.is_read)
        self.assertContains(mark_res, "1 Unread")

        # Mark broadcast unread again and test Instructor Dashboard notifications panel
        broadcast_notif.is_read = False
        broadcast_notif.save(update_fields=["is_read"])

        inst_user = User.objects.create_user(
            username="notif_instructor",
            email="ninst@edulearn.test",
            password="pw123456",
        )
        UserProfile.objects.create(user=inst_user, role="instructor")
        Instructor.objects.create(
            first_name="Ada",
            last_name="Lovelace",
            email="ninst@edulearn.test",
            specialization="Computing",
        )
        inst_notif = Notification.objects.create(
            user=inst_user,
            title="Instructor Enrollment Alert",
            message="A new learner joined your course.",
            link="/instructor/messages/",
        )

        self.client.login(username="notif_instructor", password="pw123456")
        inst_res = self.client.get(reverse("instructor_dashboard"))
        self.assertEqual(inst_res.status_code, 200)
        self.assertContains(inst_res, "dashboard-notifications-panel")
        self.assertContains(inst_res, "Instructor Enrollment Alert")
        self.assertContains(inst_res, "Platform Maintenance Notice")
        self.assertContains(inst_res, "2 Unread")
        self.assertNotContains(inst_res, "Other User Secret")

        # Mark all read from Instructor Dashboard keeps user on instructor_dashboard
        mark_all_res = self.client.post(
            reverse("notifications_mark_all_read"),
            {"next": reverse("instructor_dashboard")},
            follow=True,
        )
        self.assertRedirects(mark_all_res, reverse("instructor_dashboard"))
        inst_notif.refresh_from_db()
        self.assertTrue(inst_notif.is_read)
        self.assertNotContains(mark_all_res, "Mark All Read")


class CourseCoverImagesTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.instructor = Instructor.objects.create(
            first_name="Astha",
            last_name="Patel",
            email="astha.cover@edulearn.test",
            specialization="Full Stack",
        )
        self.courses = [
            Course.objects.create(
                title="Data Science & Analytics",
                category="data_science",
                price=Decimal("15000.00"),
                description="Statistics and machine learning fundamentals.",
                duration="8 week",
                instructor=self.instructor,
                is_active=True,
            ),
            Course.objects.create(
                title="Modern Web Development - HTML, CSS & JavaScript",
                category="web_development",
                price=Decimal("2000.00"),
                description="Build responsive frontend websites.",
                duration="6 week",
                instructor=self.instructor,
                is_active=True,
            ),
            Course.objects.create(
                title="Python Django Masterclass",
                category="web_development",
                price=Decimal("2500.00"),
                description="Learn Django from beginner to advanced.",
                duration="8 week",
                instructor=self.instructor,
                is_active=True,
            ),
            Course.objects.create(
                title="Digital Marketing Fundamentals",
                category="business",
                price=Decimal("1200.00"),
                description="SEO, campaigns, and online growth.",
                duration="4 week",
                instructor=self.instructor,
                is_active=True,
            ),
            Course.objects.create(
                title="Leadership Excellence in the Modern Workplace",
                category="business",
                price=Decimal("1800.00"),
                description="Manage stress calmly and lead teams.",
                duration="48 hours",
                instructor=self.instructor,
                is_active=True,
            ),
            Course.objects.create(
                title="Object-Oriented Programming with Python",
                category="programming",
                price=Decimal("1400.00"),
                description="Core Python OOP principles.",
                duration="5 week",
                instructor=self.instructor,
                is_active=True,
            ),
            Course.objects.create(
                title="UI/UX Design for Beginners",
                category="design",
                price=Decimal("1600.00"),
                description="Learn wireframing, Figma, and responsive design.",
                duration="12 week",
                instructor=self.instructor,
                is_active=True,
            ),
            Course.objects.create(
                title="How to",
                category="design",
                price=Decimal("999.00"),
                description="How to use graphic design to sell things and communicate.",
                duration="15 week",
                instructor=self.instructor,
                is_active=True,
            ),
            Course.objects.create(
                title="Communication Skills",
                category="other",
                price=Decimal("799.00"),
                description="Give and receive information clearly and purposefully.",
                duration="4 week",
                instructor=self.instructor,
                is_active=True,
            ),
        ]

    def test_course_cover_image_paths_exist_and_render_on_catalog_home_and_dashboard(self):
        from django.contrib.staticfiles import finders

        expected = {
            "Data Science & Analytics": "core/images/courses/data_science.jpg",
            "Modern Web Development - HTML, CSS & JavaScript": "core/images/courses/web_development.jpg",
            "Python Django Masterclass": "core/images/courses/django.jpg",
            "Digital Marketing Fundamentals": "core/images/courses/marketing.jpg",
            "Leadership Excellence in the Modern Workplace": "core/images/courses/business.jpg",
            "Object-Oriented Programming with Python": "core/images/courses/programming.jpg",
            "UI/UX Design for Beginners": "core/images/courses/design.jpg",
            "How to": "core/images/courses/graphic_design.jpg",
            "Communication Skills": "core/images/courses/other.jpg",
        }
        for course in self.courses:
            rel_path = course.cover_image_static
            self.assertEqual(rel_path, expected[course.title])
            self.assertIsNotNone(finders.find(rel_path), f"Missing static file: {rel_path}")

        # Explore Courses preserves metadata & renders topic-relevant cover images across pages
        page1_res = self.client.get(reverse("course_list"))
        page2_res = self.client.get(reverse("course_list") + "?page=2")
        self.assertEqual(page1_res.status_code, 200)
        self.assertEqual(page2_res.status_code, 200)
        list_html = page1_res.content.decode("utf-8") + page2_res.content.decode("utf-8")
        for rel_path in expected.values():
            self.assertIn(rel_path, list_html)
        self.assertIn("Students:", list_html)
        self.assertIn("Quizzes:", list_html)
        self.assertIn("View Details", list_html)

        # Home page renders cover images cleanly
        home_res = self.client.get(reverse("home"))
        self.assertEqual(home_res.status_code, 200)
        self.assertIn("/static/core/images/courses/", home_res.content.decode("utf-8"))

        # Student dashboard My Courses renders cover image for enrolled course
        stu_user = User.objects.create_user(username="cover_stu", email="cover@edulearn.test", password="pw123456")
        UserProfile.objects.create(user=stu_user, role="student")
        stu = Student.objects.create(first_name="Cover", last_name="Learner", email="cover@edulearn.test")
        Enrollment.objects.create(student=stu, course=self.courses[1], status="active")

        self.client.login(username="cover_stu", password="pw123456")
        dash_res = self.client.get(reverse("dashboard"))
        self.assertEqual(dash_res.status_code, 200)
        self.assertContains(dash_res, "core/images/courses/web_development.jpg")

    def test_inactive_and_missing_course_detail_handling(self):
        inactive_course = Course.objects.create(
            title="Adobe Photoshop for Beginners",
            category="design",
            price=Decimal("1190.99"),
            description="Photo editing and graphics.",
            duration="2 lectures",
            instructor=self.instructor,
            is_active=False,
        )

        # Anonymous / unenrolled user visiting inactive course redirects cleanly to catalog (no 404)
        anon_res = self.client.get(reverse("course_detail", args=[inactive_course.course_id]), follow=True)
        self.assertRedirects(anon_res, reverse("course_list"))
        self.assertContains(anon_res, "currently inactive or unavailable")

        # Non-existent course ID redirects cleanly to catalog (no 404)
        missing_res = self.client.get(reverse("course_detail", args=[99999]), follow=True)
        self.assertRedirects(missing_res, reverse("course_list"))
        self.assertContains(missing_res, "could not be found")

        # Enrolled student can still view an inactive course they enrolled in
        stu_user = User.objects.create_user(username="ronak_stu", email="ronak@edulearn.test", password="pw123456")
        UserProfile.objects.create(user=stu_user, role="student")
        stu = Student.objects.create(first_name="Ronak", last_name="Patel", email="ronak@edulearn.test")
        Enrollment.objects.create(student=stu, course=inactive_course, status="active")

        self.client.login(username="ronak_stu", password="pw123456")
        enrolled_res = self.client.get(reverse("course_detail", args=[inactive_course.course_id]))
        self.assertEqual(enrolled_res.status_code, 200)
        self.assertContains(enrolled_res, "Adobe Photoshop for Beginners")


class ResetPasswordToggleTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(
            username="reset_user",
            email="reset@edulearn.test",
            password="oldpassword123",
        )

    def test_reset_password_renders_show_hide_toggles_and_updates_password(self):
        session = self.client.session
        session["reset_email"] = "reset@edulearn.test"
        session["otp_verified"] = True
        session.save()

        res = self.client.get(reverse("reset_password"))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, "password-input-wrapper")
        self.assertContains(res, 'data-toggle-password="password"')
        self.assertContains(res, 'data-toggle-password="confirm_password"')
        self.assertContains(res, 'id="toggleNewPassword"')
        self.assertContains(res, 'id="toggleConfirmPassword"')
        self.assertContains(res, "icon-eye-off")

        post_res = self.client.post(
            reverse("reset_password"),
            {"password": "newsecurepassword", "confirm_password": "newsecurepassword"},
        )
        self.assertEqual(post_res.status_code, 302)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("newsecurepassword"))




