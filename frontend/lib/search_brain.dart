import 'api_client.dart';

class SearchResult {
  final String text;
  final List<dynamic> rows;

  SearchResult({
    required this.text,
    this.rows = const [],
  });
}

class SearchBrain {
  final ApiClient apiClient;
  String? accessToken;

  SearchBrain(this.apiClient, {this.accessToken});

  String get statusLabel => 'Active service and connected to backend';

  Future<void> load() async {
    // Inizializzazione rapida dello stato di connessione
    await Future.delayed(const Duration(milliseconds: 200));
  }

  /// elaborate the query and return a SearchResult
  Future<SearchResult> answer(String query) async {
    final response = await apiClient.postChat(query, token: accessToken);
    final replyText = response['reply'] ?? 'No answer from the server.';

    return SearchResult(
      text: replyText,
      rows: [],
    );
  }
}