import 'dart:convert';
import 'package:http/http.dart' as http;

class ApiClient {
  final String baseUrl;

  ApiClient({this.baseUrl = 'http://localhost:8000'});


  /// send the message to the backend FastAPI and return the response as a json object
  Future<Map<String, dynamic>> postChat(String message, {String? token}) async {
    final url = Uri.parse('$baseUrl/chat');
    final headers = <String, String>{
      'Content-Type': 'application/json',
    };

    if (token != null && token.isNotEmpty) {
      headers['Authorization'] = 'Bearer $token';
    }

    final response = await http.post(
      url,
      headers: headers,
      body: jsonEncode({'message': message}),
    );

    if (response.statusCode == 200) {
      return jsonDecode(response.body) as Map<String, dynamic>;
    } else {
      final data = jsonDecode(response.body);
      throw Exception(data['detail'] ?? 'Comunication error with the backend: ${response.statusCode}');
    }
  }
}