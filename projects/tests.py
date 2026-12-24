from django.contrib.auth import get_user_model
from rest_framework import status
from rest_framework.test import APITestCase

from .models import Membership, Project

User = get_user_model()


class ProjectAPITestCase(APITestCase):
    """One project with an owner and a member, plus a user outside it."""

    def setUp(self):
        self.owner, self.member, self.outsider = (
            User.objects.create_user(name, f'{name}@example.com', 'pw', email_verified=True)
            for name in ('owner', 'member', 'outsider')
        )
        self.project = Project.objects.create(title='Site', description='Relaunch')
        self.add(self.owner, Membership.Role.OWNER)
        self.add(self.member, Membership.Role.MEMBER)
        self.url = f'/api/projects/{self.project.pk}/'
        self.members_url = f'{self.url}members/'

    def add(self, user, role):
        return Membership.objects.create(user=user, project=self.project, role=role)

    def as_user(self, user):
        self.client.force_authenticate(user)
        return self.client

    def member_url(self, user):
        return f'{self.members_url}{user.pk}/'


class ProjectTests(ProjectAPITestCase):
    def test_anonymous_is_rejected(self):
        self.assertEqual(self.client.get('/api/projects/').status_code, status.HTTP_401_UNAUTHORIZED)

    def test_creator_becomes_owner(self):
        response = self.as_user(self.outsider).post('/api/projects/', {'title': 'New', 'description': 'x'})
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        membership = Membership.objects.get(project_id=response.data['id'])
        self.assertEqual((membership.user, membership.role), (self.outsider, 'owner'))

    def test_list_only_contains_own_projects(self):
        self.assertEqual(self.as_user(self.member).get('/api/projects/').data['count'], 1)
        self.assertEqual(self.as_user(self.outsider).get('/api/projects/').data['count'], 0)

    def test_search_and_ordering(self):
        blog = Project.objects.create(title='Blog', description='Company site')
        Membership.objects.create(user=self.owner, project=blog, role='owner')
        Project.objects.create(title='Site B', description='not mine')
        self.as_user(self.owner)
        for params, expected in (
            ({'search': 'site'}, ['Blog', 'Site']),
            ({'search': 'relaunch'}, ['Site']),
            ({'ordering': '-title'}, ['Site', 'Blog']),
        ):
            with self.subTest(params):
                results = self.client.get('/api/projects/', params).data['results']
                self.assertEqual([p['title'] for p in results], expected)

    def test_outsider_gets_404(self):
        client = self.as_user(self.outsider)
        for call in (client.get, client.patch, client.delete):
            self.assertEqual(call(self.url).status_code, status.HTTP_404_NOT_FOUND)

    def test_member_can_read_but_not_change(self):
        client = self.as_user(self.member)
        self.assertEqual(client.get(self.url).status_code, status.HTTP_200_OK)
        self.assertEqual(client.patch(self.url, {'title': 'x'}).status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(client.delete(self.url).status_code, status.HTTP_403_FORBIDDEN)

    def test_owner_can_change_and_delete(self):
        client = self.as_user(self.owner)
        self.assertEqual(client.patch(self.url, {'title': 'x'}).data['title'], 'x')
        self.assertEqual(client.delete(self.url).status_code, status.HTTP_204_NO_CONTENT)


class MemberTests(ProjectAPITestCase):
    def test_member_can_list_members(self):
        response = self.as_user(self.member).get(self.members_url)
        self.assertEqual([m['user']['username'] for m in response.data['results']], ['owner', 'member'])

    def test_listing_members_does_not_query_per_member(self):
        self.as_user(self.member)
        with self.assertNumQueries(3):  # project, count, members
            self.client.get(self.members_url)

    def test_outsider_gets_404(self):
        client = self.as_user(self.outsider)
        self.assertEqual(client.get(self.members_url).status_code, status.HTTP_404_NOT_FOUND)
        response = client.post(self.members_url, {'email': self.outsider.email})
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_owner_adds_member_by_email(self):
        response = self.as_user(self.owner).post(self.members_url, {'email': 'OUTSIDER@example.com'})
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data['role'], 'member')
        self.assertTrue(self.project.members.filter(pk=self.outsider.pk).exists())

    def test_unverified_user_cannot_be_added(self):
        """Otherwise an impostor using a colleague's address would get in."""
        User.objects.filter(pk=self.outsider.pk).update(email_verified=False)
        response = self.as_user(self.owner).post(self.members_url, {'email': self.outsider.email})
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(self.project.members.filter(pk=self.outsider.pk).exists())

    def test_add_rejects_bad_input(self):
        client = self.as_user(self.owner)
        for data in (
            {'email': 'nobody@example.com'},
            {'email': self.member.email},
            {'email': self.outsider.email, 'role': 'emperor'},
        ):
            with self.subTest(data):
                self.assertEqual(client.post(self.members_url, data).status_code, status.HTTP_400_BAD_REQUEST)

    def test_member_cannot_manage_members(self):
        client = self.as_user(self.member)
        for response in (
            client.post(self.members_url, {'email': self.outsider.email}),
            client.patch(self.member_url(self.member), {'role': 'owner'}),
            client.delete(self.member_url(self.owner)),
        ):
            self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_owner_changes_role_and_removes_member(self):
        client = self.as_user(self.owner)
        response = client.patch(self.member_url(self.member), {'role': 'owner'})
        self.assertEqual(response.data['role'], 'owner')
        self.assertEqual(client.delete(self.member_url(self.member)).status_code, status.HTTP_204_NO_CONTENT)

    def test_member_can_leave(self):
        response = self.as_user(self.member).delete(self.member_url(self.member))
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)

    def test_last_owner_cannot_leave_or_step_down(self):
        client = self.as_user(self.owner)
        url = self.member_url(self.owner)
        self.assertEqual(client.delete(url).status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(client.patch(url, {'role': 'member'}).status_code, status.HTTP_400_BAD_REQUEST)
        self.assertTrue(self.project.is_owner(self.owner))
