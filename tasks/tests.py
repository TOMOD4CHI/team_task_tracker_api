from unittest.mock import patch

from rest_framework import status

from projects.models import Membership, Project
from projects.tests import ProjectAPITestCase

from .models import Comment, Task


class TaskAPITestCase(ProjectAPITestCase):
    def setUp(self):
        super().setUp()
        self.task = Task.objects.create(
            title='Design', description='x', project=self.project, responsible=self.member,
        )
        self.task_url = f'/api/tasks/{self.task.pk}/'


class TaskTests(TaskAPITestCase):
    def payload(self, **overrides):
        return {
            'title': 'Build', 'description': 'x',
            'project': self.project.pk, 'responsible': self.member.pk, **overrides,
        }

    def test_anonymous_is_rejected(self):
        self.assertEqual(self.client.get('/api/tasks/').status_code, status.HTTP_401_UNAUTHORIZED)

    def test_member_creates_task(self):
        response = self.as_user(self.member).post('/api/tasks/', self.payload())
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertFalse(response.data['completed'])

    def test_list_only_contains_tasks_from_own_projects(self):
        self.assertEqual(self.as_user(self.owner).get('/api/tasks/').data['count'], 1)
        self.assertEqual(self.as_user(self.outsider).get('/api/tasks/').data['count'], 0)

    def test_outsider_cannot_reach_or_create_tasks(self):
        client = self.as_user(self.outsider)
        for call in (client.get, client.patch, client.delete):
            self.assertEqual(call(self.task_url).status_code, status.HTTP_404_NOT_FOUND)
        response = client.post('/api/tasks/', self.payload(responsible=self.outsider.pk))
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('project', response.data)

    def test_responsible_must_be_a_project_member(self):
        client = self.as_user(self.owner)
        for response in (
            client.post('/api/tasks/', self.payload(responsible=self.outsider.pk)),
            client.patch(self.task_url, {'responsible': self.outsider.pk}),
        ):
            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
            self.assertIn('responsible', response.data)

    def test_browsable_form_only_offers_people_from_own_projects(self):
        def offered(user, url):
            page = self.as_user(user).get(url, HTTP_ACCEPT='text/html').content.decode()
            return {u.username for u in (self.owner, self.member, self.outsider)
                    if f'<option value="{u.pk}"' in page}

        self.assertEqual(offered(self.outsider, '/api/tasks/'), set())
        for url in ('/api/tasks/', self.task_url):
            with self.subTest(url):
                self.assertEqual(offered(self.member, url), {'owner', 'member'})

    def test_outside_user_looks_the_same_as_a_missing_one(self):
        self.as_user(self.member)
        outside, missing = (
            self.client.patch(self.task_url, {'responsible': pk}) for pk in (self.outsider.pk, 9999)
        )
        self.assertEqual(outside.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(outside.status_code, missing.status_code)
        self.assertEqual(
            str(outside.data).replace(str(self.outsider.pk), 'ID', 1),
            str(missing.data).replace('9999', 'ID', 1),
        )

    def test_assignee_from_another_shared_project_is_rejected(self):
        shared = Project.objects.create(title='Shared', description='x')
        for user in (self.owner, self.outsider):
            Membership.objects.create(user=user, project=shared)
        response = self.as_user(self.owner).patch(self.task_url, {'responsible': self.outsider.pk})
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('member of the project', str(response.data['responsible']))

    def test_task_of_departed_member_stays_editable(self):
        Membership.objects.filter(user=self.member).delete()
        response = self.as_user(self.owner).put(self.task_url, self.payload(completed=True))
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['completed'])

    def test_task_cannot_move_to_another_project(self):
        other = Project.objects.create(title='Other', description='x')
        Membership.objects.create(user=self.owner, project=other, role='owner')
        response = self.as_user(self.owner).patch(self.task_url, {'project': other.pk})
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_edit_keeps_overlapping_change_to_another_field(self):
        def rename_meanwhile(serializer, attrs):
            Task.objects.filter(pk=self.task.pk).update(title='Renamed')
            return attrs

        self.as_user(self.owner)
        with patch('tasks.serializers.TaskSerializer.validate', rename_meanwhile):
            response = self.client.patch(self.task_url, {'completed': True})
        self.assertEqual((response.data['title'], response.data['completed']), ('Renamed', True))
        self.task.refresh_from_db()
        self.assertEqual((self.task.title, self.task.completed), ('Renamed', True))
        self.assertGreater(self.task.updated_at, self.task.created_at)

    def test_edit_does_not_revive_a_task_deleted_meanwhile(self):
        def delete_meanwhile(serializer, attrs):
            Task.objects.filter(pk=self.task.pk).delete()
            return attrs

        self.as_user(self.owner)
        with patch('tasks.serializers.TaskSerializer.validate', delete_meanwhile):
            response = self.client.patch(self.task_url, {'completed': True})
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertFalse(Task.objects.exists())

    def test_only_owner_deletes_task(self):
        response = self.as_user(self.member).delete(self.task_url)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        response = self.as_user(self.owner).delete(self.task_url)
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)


class TaskFilterTests(TaskAPITestCase):
    def setUp(self):
        super().setUp()
        self.other = Project.objects.create(title='Other', description='x')
        Membership.objects.create(user=self.owner, project=self.other, role='owner')
        self.hidden = Project.objects.create(title='Hidden', description='x')
        self.make('Write docs', completed=True)
        self.make('Deploy', project=self.other, description='Ship the design')
        self.make('Design secrets', project=self.hidden, responsible=self.outsider)

    def make(self, title, **overrides):
        return Task.objects.create(**{
            'title': title, 'description': 'x', 'project': self.project,
            'responsible': self.owner, **overrides,
        })

    def get(self, **params):
        return self.as_user(self.owner).get('/api/tasks/', params)

    def titles(self, **params):
        return [task['title'] for task in self.get(**params).data['results']]

    def test_filters(self):
        for params, expected in (
            ({}, ['Deploy', 'Write docs', 'Design']),
            ({'project': self.project.pk}, ['Write docs', 'Design']),
            ({'responsible': self.member.pk}, ['Design']),
            ({'completed': 'true'}, ['Write docs']),
            ({'completed': 'false', 'project': self.other.pk}, ['Deploy']),
        ):
            with self.subTest(params):
                self.assertEqual(self.titles(**params), expected)

    def test_search_covers_title_and_description_but_not_foreign_projects(self):
        self.assertEqual(self.titles(search='design'), ['Deploy', 'Design'])

    def test_ordering(self):
        self.assertEqual(self.titles(ordering='title'), ['Deploy', 'Design', 'Write docs'])
        self.assertEqual(self.titles(ordering='-title'), ['Write docs', 'Design', 'Deploy'])

    def test_ordering_ties_are_stable_across_pages(self):
        self.assertEqual(self.titles(ordering='completed'), ['Deploy', 'Design', 'Write docs'])

    def test_hidden_project_looks_the_same_as_a_missing_one(self):
        hidden, missing = self.get(project=self.hidden.pk), self.get(project=99999)
        self.assertEqual(hidden.status_code, status.HTTP_200_OK)
        self.assertEqual((hidden.status_code, hidden.data), (missing.status_code, missing.data))

    def test_invalid_filter_value_is_rejected(self):
        for value in ('abc', '1.5', '-1', '1e49', '9' * 30):
            for name in ('project', 'responsible'):
                with self.subTest(name=name, value=value):
                    response = self.get(**{name: value})
                    self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_listing_does_not_query_per_task(self):
        self.as_user(self.owner)
        with self.assertNumQueries(2):  # count, tasks
            self.client.get('/api/tasks/')


class CommentTests(TaskAPITestCase):
    def setUp(self):
        super().setUp()
        self.comments_url = f'{self.task_url}comments/'
        self.comment = Comment.objects.create(task=self.task, author=self.member, content='hi')
        self.comment_url = f'{self.comments_url}{self.comment.pk}/'

    def test_author_is_always_the_requester(self):
        response = self.as_user(self.owner).post(
            self.comments_url, {'content': 'ok', 'author': self.member.pk},
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data['author']['username'], 'owner')

    def test_outsider_gets_404(self):
        client = self.as_user(self.outsider)
        self.assertEqual(client.get(self.comments_url).status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(client.post(self.comments_url, {'content': 'x'}).status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(client.delete(self.comment_url).status_code, status.HTTP_404_NOT_FOUND)

    def test_comment_is_only_reachable_through_its_task(self):
        other = Task.objects.create(title='o', description='x', project=self.project, responsible=self.owner)
        url = f'/api/tasks/{other.pk}/comments/{self.comment.pk}/'
        self.assertEqual(self.as_user(self.member).get(url).status_code, status.HTTP_404_NOT_FOUND)

    def test_only_author_edits(self):
        response = self.as_user(self.owner).patch(self.comment_url, {'content': 'no'})
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        response = self.as_user(self.member).patch(self.comment_url, {'content': 'yes'})
        self.assertEqual(response.data['content'], 'yes')

    def test_author_and_project_owner_can_delete(self):
        own = Comment.objects.create(task=self.task, author=self.owner, content='mine')
        response = self.as_user(self.member).delete(f'{self.comments_url}{own.pk}/')
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        response = self.as_user(self.owner).delete(self.comment_url)
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        response = self.as_user(self.owner).delete(f'{self.comments_url}{own.pk}/')
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
